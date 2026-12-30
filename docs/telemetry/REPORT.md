# Telemetry report

Local logging, analytics and an exact prompt trace for the AI Tutor. Branch `feat/telemetry`. Since the sync update
(section 14) it also uploads to the project's Supabase; the original build made no network calls, added no dependency
(stdlib `sqlite3`, `threading`, `zipfile`; PyYAML was used once, outside the
repo, to merge the API paths into `docs/architecture/openapi.yaml`).

## 1. What was found (the brief assumed less)

The repo already had structured logging (`api/telemetry/logs.py`: JSON lines, rotation, a queue thread), a per-turn
`TurnRecord`, a CSV and a `prompts.jsonl` writer. The work therefore *extends* that stack (see `PLAN.md`): the registry
sits inside the existing `log_event`, the recorder is a `TurnLog` that wraps the existing one, and `prompts.jsonl` is
replaced by `trace.db` only when telemetry is on. The real statuses are `completed | cancelled | failed`; those are the
constants used everywhere (`ok` appears nowhere).

## 2. What was built

`backend/src/ai_tutor/telemetry/` (about 2,900 lines) and its tests (about 2,000 lines).

| Module | Job |
|---|---|
| `registry.py` | Every event, default level, allowed fields, whether it is kept; installed into `common.logs.log_event` |
| `http_policy.py` | `http.request` levels, quiet routes (by template), the bounded 404 limiter |
| `redact.py` | Stack traces for turn-tied lines: frames and exception class, never the message |
| `hub.py` | Bounded priority queue + one writer thread; drop DEBUG then INFO, count drops; degraded-file handling; disk watchdog |
| `store.py` | `telemetry.db` / `trace.db` schemas, forward-only migrations, WAL + `auto_vacuum=INCREMENTAL` |
| `recorder.py` | The per-turn probe, path derivation, the row builder, `TelemetryTurnLog` |
| `hooks.py` | The one-line calls the rest of the app makes; each is a no-op when off and cannot raise |
| `columns.py` | The 46 `turns` columns, their meaning, and the column contract (`violations`) |
| `views.py`, `queries.py`, `pricing.py` | The SQL views (percentiles in one place), every number the API returns, cost |
| `api.py`, `export.py` | The 11 routes; health, the trace read, the export zip |
| `retention.py`, `lifecycle.py`, `config.py`, `constants.py` | Janitor, start/stop, `[telemetry]` settings, vocabulary |

## 3. Requirement → test

Tests are in `backend/src/ai_tutor/telemetry/tests/` (`harness.py` = the scenario harness; `seed.py` = the seeded dataset).

| Requirement | Test(s) |
|---|---|
| One `turn.completed`/`turn.failed` per turn; INFO lines per turn under a limit (3) | `test_scenarios::test_exactly_one_terminal_event_per_turn_and_few_info_lines`, `test_noise::test_one_turn_is_a_handful_of_info_lines_and_stage_detail_is_debug` |
| Exact `mode, answered_by, online_attempted, fallback_reason, model, model_chain, status, total_ms` per scenario; `started_ms` set | `test_scenarios`: online success; online failure then local (7 reasons); fallback timeout; switch off; pause; refusal; interrupted; guardrail card; multi-turn with history and memory |
| Column contract per scenario | `columns.violations` asserted in `test_scenarios` (online, local, failed) |
| Reason mapping is pinned to the providers' own messages | `test_scenarios::test_the_reason_mapping_is_pinned_to_the_providers_own_messages` |
| Hybrid owns the WARNING, provider line is DEBUG | `test_scenarios::test_a_failure_is_one_warning_the_hybrid_owns_and_the_provider_line_is_debug` |
| Session/profile numbers vs independent arithmetic on a seeded multi-day set | `test_api::test_session_summary_matches_hand_arithmetic`, `test_profile_summary_and_patterns`, `test_overview_counts_are_exact` |
| Every catalog metric × bucket returns the right points | `test_api::test_every_metric_and_bucket_returns_the_right_points` (23 metrics × 3 buckets), fill/group/cost tests |
| Invalid enums are 422 and list valid values; ranges, cursors | `test_api::test_invalid_enum_values_are_422_and_name_the_valid_ones`, `test_a_range_with_too_many_buckets_and_a_backwards_range_are_422` |
| Every route documented in OpenAPI | `test_api::test_every_telemetry_route_is_documented` |
| Loopback only | `test_api::test_the_telemetry_routes_are_loopback_only` |
| PII canaries absent from logs, telemetry.db, token-less responses, redacted export; present only in trace.db, the gated response, the full export | `test_pii` (5 tests) |
| Missing/wrong token → 403, no text; token never logged; dev vs packaged | `test_pii::test_missing_or_wrong_token_is_403_and_returns_no_text`, `test_an_unset_admin_token_...` |
| Exception messages never reach a log; class and frames do | `test_pii::test_the_exception_message_never_reaches_a_log_but_its_class_does` |
| `trace_capture` modes, `skip_reason`, sampling | `test_resilience`: off, failures (+ sample 0/1), not_run, disk_low |
| 100 polls of `/api/v2/online` → 0 INFO lines, 0 events; 5xx, slow, POST /turns logged; 404 limiter; idle volume | `test_noise` (8 tests) |
| Telemetry API traffic never becomes an event it shows | `test_noise::test_telemetry_api_traffic_is_quiet_and_never_becomes_an_event` |
| Unknown event field raises under test, dropped in production | `test_noise::test_unknown_event_fields_are_dropped_in_production_and_raise_under_test` |
| Unwritable / corrupt / locked DB: app and turns carry on; `enabled=false` creates no files; clean shutdown flushes; recorder bug is harmless | `test_resilience` |
| Queue overflow drops DEBUG then INFO, counts, never blocks | `test_resilience::test_overflow_...`, `test_a_stuck_writer_never_blocks_a_caller` |
| Janitor purges per policy, shrinks files, never touches tutor.db | `test_retention_export::test_the_janitor_purges_by_policy_...`, `..._not_purged_while_it_is_under_its_cap` |
| Export tables == `sqlite_master`, counts and SHA-256 match, snapshots pass `integrity_check`, redacted is canary-free | `test_retention_export` (5 tests) |
| Enqueue p99 < 1 ms; median added turn latency < 5 ms; overview/timeseries < 300 ms on 20k turns | `test_overhead` |
| Existing suites, lint, type-check, build | section 6 |

## 4. Event registry

Every event the app logs, in `registry.py`. The default level applies when the call names none; an event whose default
is DEBUG stays DEBUG even where the call site wrote INFO (that is how ~25 stage-detail lines went quiet without editing
their call sites); WARNING and above are never lowered. "Kept" = copied to `telemetry.events` at INFO and above.

| Event | Default | Kept | Fields (besides the context ids) |
|---|---|---|---|
| `app.started` / `app.stopping` / `app.stopped` | INFO | yes | version, profile, hash, OS, CPU, RAM, python, log dir / reason / uptime_s, dropped_events |
| `profile.created` / `.updated` / `.deleted` / `.privacy_changed` | INFO | yes | class_level / `changed` = field **names** / choice, policy_version |
| `session.created` / `session.deleted` | INFO | yes | class_level, subject, language |
| `turn.completed` | INFO | no (it is the `turns` row) | every metric of the row: ids, mode, answered_by, online_attempted, fallback_reason, model, model_chain, failed_stage, status, error_code, sizes, timings, tokens, guardrail labels, `trace` (captured or why not) |
| `turn.failed` | ERROR (failed) / WARNING (cancelled) | no | same fields |
| `turn.refused` | INFO | yes | code |
| `llm.online_failed` | WARNING | yes | chat_model, code, before_first_word, pause_s |
| `llm.online_back`, `llm.online_switched` | INFO | yes | chat_model / online_enabled |
| `model.warmed`, `embedding.warmed`, `embedding.loaded`, `library.opened`, `prompts.version`, `tutor_db.migrated`, `tutor_db.column_added` | INFO | yes | durations, counts, versions |
| `model.warm_failed`, `embedding.warm_failed`, `prompts.fetch_failed`, `prompts.rejected`, `tutor_db.recovered`, `memory.*_failed` | WARNING | yes | a code or exception class |
| `memory.job_finished` | INFO | yes | accepted, rejected, latency_ms, job_id, profile_id, turn_id |
| `guardrail.distress_flagged`, `guardrail.withdrawn` | INFO | yes | labels only |
| `ingestion.job_finished` | INFO / WARNING (failed) | yes | job_id, status, chunks, duration_ms, error_code (no title) |
| `speech.stt_finished` | INFO | no | audio_ms, decode ms |
| `speech.tts_finished` | DEBUG (WARNING on error) | no | chars, synthesis ms (the TTS route's own `tts_synthesis` line is DEBUG on success and ERROR on failure) |
| `http.request` | INFO only for status ≥ 400, ≥ `slow_ms`, or a write to profiles/sessions/turns; else DEBUG; quiet routes always DEBUG | no | method, route template, status, duration_ms |
| `http.unmatched_route` | WARNING, once per (method, path) per 10 min | no | path, suppressed count |
| `telemetry.started`, `.degraded`, `.disk_low`, `.disk_ok`, `.janitor` | INFO / WARNING | no | the numbers |
| DEBUG detail (≈45 events): `turn.stage`, `turn.prompt`, `turn.interaction`, `turn.filter_timing`, `turn.history_built`, `turn.memory_assembled`, `rag.searched`, `rag.retrieved`, `embedding.encoded`, `llm.online_skipped`, `memory.extraction_*`, `memory.gate_fired`, `practice.*`, `suggestions.*`, `guardrail.input` … | DEBUG | no | numbers, ids, labels |

The complete list with every field is `REGISTRY` in `registry.py` (92 events).

## 5. Databases

`telemetry.db` (no student text) and `trace.db`, beside `tutor.db` (or `AITUTOR_TELEMETRY_DIR`); WAL,
`auto_vacuum=INCREMENTAL`, `PRAGMA user_version` migrations in `store.py`.

* `turns`: one row per turn, the 46 columns of `columns.py` (identity, path, size, history, retrieval, memory,
  prompt/tokens, latency, guardrails). `retrieval_hits(turn_id, rank, chunk_id, book_id, distance, sent_in_prompt)`,
  `turn_memory_used(turn_id, memory_id)`, `sessions(session_id, profile_id, device_id, created_ms, class, subject,
  language)`, `events(event_id, ts_ms, level, event, profile_id, session_id, turn_id, request_id, payload JSON)`.
* `trace.db`: `turn_trace(turn_id PK, created_ms, profile_id, session_id, student_query, response_text, llm_messages,
  rag_chunks, memories_used, history_message_ids, template_set, template_version, model, model_params, finish_reason,
  raw_error, skip_reason)`.
* Sync queue (`telemetry.db`, schema 3, `store.add_sync_queue`): `sync_meta(source_id)` names the file;
  `sync_queue(sequence, table_name, row_key, operation)` has one entry per changed row (see section 15).
* Views (temp, per read connection, because they use the one `pct()` percentile aggregate): `v_session_summary`,
  `v_profile_summary`.

Column contract (enforced by `columns.violations` in the scenario tests): `always`; `when_prompted`; `when_retrieved`;
`when_retrieval_ran`; `when_answered`; `when_online`; `when_local`; `when_usage_reported`; `when_cache_reported`;
`when_generation_measurable`; `on_failure`/`on_failed`; `when_fallback`; `when_online_failed`; `when_found`;
`never_required`. Those that must be NULL otherwise are listed in `MUST_BE_NULL_OTHERWISE`.

## 6. Configuration

`[telemetry]` (absent = off): `enabled`, `dir`, `trace_capture` (`off|failures|all`), `sample_rate`, `queue_size`,
`events_days` (30), `events_warning_days` (180), `trace_days` (90), `trace_max_mb` (500), `telemetry_budget_mb`,
`min_free_disk_mb`, `janitor_interval_s`, `pricing_file`, `shadow_model`, `slow_turn_ms`.
`[logging]` additions: `debug_log`, `debug_level`, `debug_file`, `debug_rotate_mb`, `debug_keep`, `log_file`,
`console_level`, `slow_ms`, `quiet_routes` (plus the existing `level`, `levels`, `console`, `file`).
Environment: `AITUTOR_TELEMETRY_DIR`, `AITUTOR_ADMIN_TOKEN`, `AITUTOR_TELEMETRY_STRICT` (tests). `dev.toml`:
telemetry on, trace `all`, `debug.log` on. `reference-8gb.toml` (packaged): telemetry on, trace **`off`**, `debug.log` off.

## 7. Hooks

Listed, with the steps to remove each, in [`REMOVAL.md`](REMOVAL.md): 40 marked lines in 13 existing files, plus the
few unmarked lines they need (an import, a local variable) that the same page lists.

## 8. Test results

Baseline (commit `cb4262c`, before any change): backend `2456 passed, 8 failed, 4 skipped` in a clean worktree (6 of the 8
need model assets that are git-ignored and absent from a worktree; they pass in the main checkout). The two that fail in
the main checkout too, unchanged by this work: `test_log_viewer` (2 tests). One more,
`test_memory_wiring::test_switching_to_im_in_mid_chat_sweeps_only_later_questions`, fails in isolation at the baseline
commit as well (it passed once in the baseline full run: it depends on timing).

With the feature (main checkout, final run): `4 failed, 2610 passed, 1 skipped` in 11 minutes. The 4 failures are all
pre-existing: `test_log_viewer` ×2 (fail at the baseline in the main checkout and the worktree) and two tests in
`test_memory_wiring.py` that depend on the Windows clock's resolution (`sleep(0.01)` between timestamps): they pass or
fail at random at the baseline too (4 of 6 runs failed on the unmodified baseline commit, 3 of 6 with the feature).
The 2,610 include the 147 new telemetry tests (`src/ai_tutor/telemetry/tests`), which all pass.
Frontend (source untouched; its generated API types were regenerated
from the extended `openapi.yaml`): `pnpm lint` clean; `pnpm typecheck` clean; `pnpm build` ok; `pnpm test`
`327 passed, 3 failed` (all in `PracticeCard.test.tsx`: `navigator is not defined`; the same 3 fail with the baseline
`openapi.yaml`) plus 7 vitest worker start-up errors
(`Cannot read properties of undefined (reading 'bind')`): environment failures in code this work does not touch.

## 8a. Removal check

`REMOVAL.md` was followed literally on the local branch `scratch/remove-telemetry` (a worktree of the feature's last
commit; not pushed): the package, docs, config blocks and every hook were removed by hand, step by step. Then:

* `grep -rn "ai_tutor.telemetry\|telemetry-hook" backend/src` printed nothing;
* `git diff cb4262c -- backend docs frontend` (the baseline commit) printed nothing: the removal restored the baseline tree
  byte for byte, so the steps are complete and nothing else depended on the feature;
* the backend suite on that tree, in the same clean-worktree conditions as the baseline run: `9 failed, 2455 passed,
  4 skipped`, against the baseline's `8 failed, 2456 passed, 4 skipped`. The failures are the same 8 (2 log viewer, 6 that
  need git-ignored model assets) plus the clock-resolution test `test_switching_to_im_in_mid_chat_...` that flaps at the
  baseline too (section 8).

(The `conftest.py`, profile TOML and `openapi.yaml` steps were done with `git checkout cb4262c -- <file>`, which is the
same as deleting what the steps list for those three files.)

## 9. Benchmarks (this machine, Windows, Python 3.12)

| Measure | Target | Result |
|---|---|---|
| Enqueue (`Hub.submit`), 20,000 calls | p99 < 1 ms | p50 1.5 µs, p99 5.1 µs, p99.9 40 µs, max 0.87 ms |
| Median added turn latency (40 turns on/off, scripted models, through HTTP) | < 5 ms | −3.9 … +1.6 ms across runs (noise-level; turn ≈ 215 ms in the TestClient) |
| `/overview`, 20k turns, 20 days | < 300 ms | 192 ms |
| `/timeseries` p95 total by hour × mode / turns by day / shadow cost by day | < 300 ms | 78 / 7 / 66 ms |
| Idle volume, 5.5 minutes with nothing happening | ≤ ~10 INFO lines/min | 0 lines/min in `backend.log` and in `debug.log` |
| Idle volume, 60 s of UI-style polling (60 requests) | ≤ ~10 INFO lines/min | 0 in `backend.log` (60 DEBUG lines in `debug.log`) |

## 10. Live check (the real app, scripted models, curl)

Samples are in `API_GUIDE.md`. Log volume for the same turns:

| | INFO lines tied to a turn |
|---|---|
| Before (baseline code, 2 turns, fake model) | `turn.filter_timing` ×14, `turn.stage` ×8, `turn.prompt` ×2, `turn.interaction` ×2, `turn.completed` ×2 (28, 14 per turn) plus `http.request` for each of 9 requests, polls included |
| After (4 turns, 1 failed online, 8 polls and health checks) | `turn.completed` ×4 and one `http.request` (the POST) per turn: 2 per turn; polls DEBUG |

With `enabled = false` the same scenario on the baseline tree and on this tree produced the same files and the same
normalised log lines (only the version string and a model-asset warning differ, both environmental).

## 11. Deviations and judgment calls

* **Commits.** M2, M3 and M4 are one commit: the wiring in `api/main.py` imports the API, and the API reads the export, so
  none stands alone. M0, M1 and M2–4 are separate; this report, the guides and the final fixes are the last.
* **`log_event` keeps its signature** `(logger, event, msg, *, level, **fields)`; the brief's `log_event(level, event, **fields)`
  would have touched every call site. `level` became optional (the registry supplies it).
* **Statuses** are the code's own (`completed|cancelled|failed`); "interrupted" is `cancelled`; "refused" is a guardrail
  label on a completed turn, or a `turn.refused` event when `start()` rejects a question.
* **`mode` for a turn that consulted no model** (a fixed reply: crisis card, "not in your textbooks") is `offline`,
  `answered_by none`. `not_ready` exists in the vocabulary but no current provider produces it.
* **`failed_stage`** is the code's own last stage: a failure before the first word says `retrieved`, not `streaming`.
* **Column-contract vocabulary** has more rules than the five in the brief (`when_prompted`, `when_retrieved`, …) because
  five could not say when retrieval or history columns are filled.
* **`retrieval_ms` of 0 is stored as NULL** (a real search takes ≥ 1 ms; the code builds `0` for skipped searches).
* **No prices shipped** (`pricing.toml` is a commented template): costs are `null` until someone fills it. The demo and the
  tests use clearly marked sample prices.
* **Views are TEMP views** created on each read connection, because they use the `pct()` aggregate that SQLite lacks.
* **`history_messages`** is 2 × exchanges: the history is one text block, not separate messages.
* **`turn_memory_used`** is found by text: a memory counts if its value is in the prompt that was sent. The code has no
  per-prompt memory ids.
* **Trace for a turn with no model** (card, not-in-books) keeps the query and reply with `llm_messages` NULL.
* **`template_version`** is NULL: the code does not expose the fetched online template's version per turn.
* **OpenAPI.** The paths were merged into `docs/architecture/openapi.yaml` by a script from the app's own schema; no
  frontend source changed (the generated types did).
* **Lint/type-check of the new Python** was not run: neither ruff nor mypy is installed in the backend environment.

## 12. Limitations

* One writer thread and one queue: a very long outage of the disk drops rows (counted in `/health`), by design.
* The janitor's trace cap is soft: recent rows are never purged for size.
* `GET /overview` on very large histories grows with the rows in the window (≈10 µs/row here); there are no rollups by design.
* The 404 limiter and the unmatched-path memory are per process.
* A student's message that the L1 filter does not catch is still stored in `trace.db` when capture is on.
* Windows, macOS and Linux paths were not all exercised; only Windows was.

## 13. Follow-ups

Encrypt `trace.db` at rest; a per-profile consent for trace capture and a retention choice in the UI; expose the fetched
online template's version to fill `template_version`; ship real prices once the gateway's are known; a small dashboard
over `/timeseries`; speech WebSocket events (`speech.stt_finished` only covers the clip route today); lint and type-check
the new package in CI.

## 14. Sync, deletion and privacy fixes (branch `fix/telemetry-sync`)

**Privacy.**

* No path or user name: `common/path_redaction.py` is the one function. A path below the app keeps that part
  (`backend\data\user-library.db`), any other keeps its file name; the OS user name and tokens are masked. It runs on log
  records (`_Handoff.prepare`), registry fields (so `log_dir`, `db_path`, `dir`), event payloads before they are written,
  and the log files inside an export. A forward-only migration (`store.scrub_paths`, schema 2) scrubs rows already in
  `telemetry.db`, then vacuums (`VACUUM`, then a WAL checkpoint).
* No student text in an installed app: `TelemetrySettings.of(profile, packaged)` forces `enabled`, `sync`, and
  `trace_capture = "off"` when installed (profile and environment ignored); the code default is now `off`.
  `privacy.cleanup_installed` deletes `trace.db` that holds text, `prompts.jsonl`, `*.zip` beside the databases and
  `telemetry-export-*` temp folders. `prompts.jsonl` was already refused when installed. Development may opt in.
* `scope=full` no longer needs the admin token (still loopback only); `include_trace=true` does. Snapshots use
  `VACUUM INTO`, so rows deleted from `tutor.db` are not in the copy.

**Deletion** (`telemetry/purge.py`, hook `profile_deleted`): a hash of the profile id and `purge_pending` go to
`purge.json` first. The hub then refuses anything of that profile, including rows queued or from a running turn, and its
writer deletes the profile from `turns`, `sessions`, `events` (also by turn/session/profile id inside a payload),
`retrieval_hits`, `turn_memory_used` and `trace.db`, with `secure_delete`, vacuum and checkpoint, and rewrites the logs
without its lines. Only hashes are kept, so an unfinished purge is found at the next start. The sync worker then deletes
every cloud zip, uploads a clean database and Full zip, and only then clears `purge_pending`.

**Sync** (`ai_tutor/sync/`, started and stopped by the lifespan; stdlib `urllib`, no new dependency): see the module
docstring in `worker.py` and section 15. The endpoint is the online gateway's functions URL (`AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL`
without `/tutor-llm`, or `config/online.json`), the token is the existing enrollment token. State is
`sync_state.json` (atomic). `/health` shows `sync.state`. In development, `AITUTOR_SYNC_URL` and
`AITUTOR_SYNC_TOKEN` (both or neither) override the endpoint and token; an installed app ignores them.
(Section 14 describes the first version, which uploaded `telemetry.db`; section 15 replaces that upload.)

**Supabase**: the private `telemetry` bucket, `telemetry_sync_settings` (one row per laptop, `device_id` its primary key,
copied from the one-row `telemetry_sync_defaults` when the laptop enrolls; migration `20261231120000`), and the
`telemetry-sync` function. Enrollment is unchanged.

## 15. Rows in Postgres, per laptop (replaces the `telemetry.db` upload)

**What changed.** The app no longer uploads `telemetry.db`. Each laptop's `turns`, `sessions`, `events`,
`retrieval_hits` and `turn_memory_used` are mirrored as rows in Postgres (`supabase/migrations/20261230120000_telemetry_rows.sql`),
and the Full export zip is unchanged. Chat, enrollment and the turn pipeline are untouched: nothing in `tutor/` or the
hooks changed.

**Device.**

* A forward-only migration (`store.add_sync_queue`, schema 3) adds `sync_meta(source_id)`, `sync_queue` and AFTER
  INSERT/UPDATE/DELETE triggers on the five tables, and queues the rows already there once (the backfill), in the same
  transaction as the version bump. The triggers see every write, including `INSERT OR REPLACE`, the janitor's `DELETE`
  and a profile's purge, with no change to the code that writes.
* The queue holds keys only, one entry per row: a row changed again replaces its entry (a changed key queues a delete of the
  old one), so a long offline period costs one entry per changed row, never one per change, and a delete is never merged away.
* `sync/rows.py` reads the oldest entries in one snapshot, with each row as it is now, at most 200 rows and about 400 KB
  per batch. `COLUMNS` says how every column is sent; a column not listed there is left out and only its name is logged (a
  test fails when a migration adds one without listing it). Texts are redacted again and stripped of NUL; a value of the wrong
  type goes to `extra`.
* The worker sends a batch with a number above any it sent before (saved first), takes the entries out only after the
  answer and only if they did not change meanwhile, and repeats until the queue is empty. A server that holds a newer
  number answers `stale` and the number is raised. A request the server refuses for good (400/422) is halved until the
  one row is found and set aside until restart, so one row never holds back the rest. Failures only raise `SyncError`, which the
  thread's loop retries with backoff; the tutor never waits on it.
* A recreated database has a new `source_id`, so its rows are new cloud rows. Nothing is deleted in the cloud because rows
  are missing locally; a database that cannot be read only makes the pass fail.
* Profile deletion: the purge deletes the local rows (the triggers turn their queued writes into deletes, so nothing of the
  profile is left queued to be sent, and the hub's tombstone still refuses new rows). The worker then calls `sync_purge` with the
  tombstone hashes, which deletes the profile's rows in every database of the laptop and every event whose payload (valid JSON
  or not) names the profile, a turn or a session of it, then removes any legacy `telemetry.db`, builds and uploads a
  zip without the profile, prunes to the latest two as after N turns (which resets the N-turn count), and clears
  `purge_pending`. No cloud zip is deleted before the new one is up (offline, or a failed upload: it stays pending and is
  retried), so **the previous zip still holds the deleted profile until it is pruned**. A zip that goes up while a profile is
  being deleted is deleted again (remembered in `sync_state.json` if that fails) and the zip after the deletion replaces it.
  A sync running during the deletion stops before its next request (the epoch check), and a batch already on its way is
  deleted again by the purge, which runs after it.

**Cloud.** Typed tables with `device_id` (references `tutor_devices`) and `source_id` in every primary key, `extra jsonb`,
indexes on `(device_id, timestamp)`, `(device_id, turn_id)` and so on, RLS on with no policy, nothing granted to `anon` or
`authenticated`, and the view `telemetry_turns_by_laptop`. `telemetry_apply_batch` and `telemetry_purge_profiles` run in one
transaction each, lock the source row so one database's requests apply one at a time, ignore a request that is not newer
than the last, refuse a laptop that is turned off, and write `device_id` and `source_id` into rows themselves. The Edge
Function takes `device_id` only from the token and accepts only the five tables. `events.payload` is stored as text and in
`payload_json` only when it is valid JSON. The function still answers the old `telemetry.db` upload, so apps that are not
updated keep working.

**Cleanup.** The app deletes nothing of the old uploads, except a deleted profile's legacy `telemetry.db`.
`tools/cleanup_legacy_telemetry.py` (dry run by default) lists or deletes the rest once every database of a laptop is backfilled
(`telemetry_sync_sources.backfilled_at`) and the old file has not been written for 14 days.

**Tests.** `sync/tests/test_rows.py` (queue, classification, preparation), `sync/tests/test_sync.py` (fake cloud: mirror after
inserts, updates, deletes and janitor purges; offline, restart, lost answers, partial batches, late and repeated requests, a
lost counter, a refused row, backfill, a recreated or unreadable database, a laptop turned off, no text, tokens or paths in
the rows; deletion offline, during a batch, with valid and invalid payloads, and of a legacy file),
`tools/tests/test_cleanup_legacy_telemetry.py`, and `supabase/tests/test_telemetry_rows.py` (the migration and functions on a real
Postgres 16: whole-batch atomicity, stale numbers, one laptop cannot touch another's rows, invalid JSON payloads, profile
purge, RLS and grants).

**Not verified.** The Edge Function was type-checked (`deno check`) but not run, and not against PostgREST or a real
Supabase project; the migration and functions ran on a local Postgres 16, not Supabase's (whose roles were recreated by
hand). Nothing was deployed. Two laptop users of one `device_id` can still overwrite each other's old `telemetry.db` (the
cleanup waits 14 days for that); their new rows are separate (one `source_id` each). Load, size and latency of a large first backfill were not measured.

**Not verified.** The Edge Function and Storage upload (raw `PUT` with `x-upsert`) against a real project; Deno type-check;
the packaged installer and launcher. The tests use a fake server. An installed laptop can stay unenrolled: it has
no gateway in its settings, was offline during Setup, was refused (`max_new_devices_per_hour`), or was turned off; its data
waits and the worker reads `online.json` again each pass. One laptop shared by several Windows users has one `device_id`
folder, so their `telemetry.db` files overwrite each other (each user has their own data folder and token).
