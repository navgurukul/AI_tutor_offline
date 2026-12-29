# Telemetry plan (M0 discovery)

Branch `feat/telemetry`. Everything new lives in `backend/src/ai_tutor/telemetry/`; existing files get
only one-line hooks marked `# telemetry-hook` (list in `REMOVAL.md`).

## 1. What the code already has (the brief assumed less)

The repo is not "default logging only". Discovery found a mature stack that this feature extends
rather than replaces:

| Area | Existing code | Consequence |
|---|---|---|
| Logging setup | `api/telemetry/logs.py`: `configure_logging`, JSON lines to `backend.log` (10 MiB x 5), pretty console, queue + listener thread, uvicorn takeover. Settings = `[logging]` in the profile TOML (`LoggingSettings`). | M1 adds `debug.log`, device id, per-file levels/paths and the event registry to it. No rewrite. |
| Context ids | `common/logs.py`: contextvars `request_id, profile_id, session_id, turn_id`; `log_event(logger, event, msg, *, level, **fields)` used by ~15 modules. | Keep that signature (changing it would refactor every caller). Add `device_id` and registry validation inside it. The brief's `log_event(level, event, **fields)` is this same helper in its existing shape. |
| Per-turn metrics | `common/telemetry.py`: `TurnRecord`, `PromptCapture`, `TurnLog` port; `api/telemetry/turns.py` `FileTurnLog` writes the `turn.completed` event, `turns-backend.csv` and **`prompts.jsonl`**. `TurnService` builds the record in `_TurnMeter` and calls `record()` in the `finally` of `run()`. | The new recorder is a `TurnLog` that wraps `FileTurnLog` (one hook in `main.py`). With telemetry on, `prompts.jsonl` is replaced by `trace.db`; with it off, behaviour is unchanged. |
| Request middleware | `api/middleware/request_id.py` logs every request as INFO `http.request`. | Noise rules are applied there through a thin hook. |
| Config | Profile TOMLs in `backend/profiles/` (`dev`, `reference-8gb` = packaged, `test`); env override `AITUTOR__SECTION__KEY`. `PACKAGED` env marks a packaged build (`is_packaged`). | New `[telemetry]` section; absent = disabled. |
| tutor.db | `AITUTOR_TUTOR_DB_PATH`, default `backend/data/tutor.db` (`composition/build.py::tutor_db_path`). | `telemetry.db`, `trace.db`, `device_id` go beside it; `AITUTOR_TELEMETRY_DIR` overrides. |
| OpenAPI | Runtime FastAPI schema + hand-kept contract `docs/architecture/openapi.yaml` -> `pnpm gen:api`. | Telemetry routes are documented in the runtime schema (a test enforces it) and mirrored into the yaml. |
| Device id | none existing (`install_id` appears only in a prompt-publishing tool). | Generated once, kept in `device_id` beside tutor.db. |

## 2. The turn pipeline (as built)

`POST /api/v2/profiles/{p}/sessions/{s}/turns` -> `TurnService.start()` (profile lookup, `_claim()` = one turn at a
time + model health, L1 input check, creates the session if none, `add_turn`) -> `run()` (retrieval ->
`_prompt()` twice: local and online -> `ChatModel.stream()` -> output filters -> `AnswerFinished`) -> `finally:`
`TurnLog.record()`, `sessions.finish_turn()`, memory hook, `TurnLog.capture()`.

Terminal states in the real code (`TurnStatus` in `common/telemetry.py`): **`completed`, `cancelled`, `failed`**.
These are the constants used everywhere (`telemetry/constants.py`). Mapping to the brief's words:

* completed -> `completed`; interrupted -> `cancelled` (student stopped the stream, or an accepted turn never ran);
  failed -> `failed`.
* "refused" has two meanings in the code and both are kept:
  * a model/content refusal (`ContentRefused`, or the L4 filter withdrawing the answer) ends as `status=completed`
    with `guardrail_output` in (`refused`, `withdrawn`): the student got a replacement reply. `/overview.refused`
    counts these.
  * `start()` rejecting a question (`TurnInProgress`, `ModelUnavailable`, unknown profile/session) logs
    `turn.refused` **before a turn id exists**: no `turns` row, only an event; counted as `refused_requests`.

## 3. Hybrid provider

`llm/providers/hybrid/chat.py::HybridChatModel.stream()`:

| Situation | Code path | `mode` | `fallback_reason` |
|---|---|---|---|
| Switch off (`set_online_enabled(False)`) | `_primary_due()` false, `online_enabled` False | `offline` | NULL |
| After-failure pause | `_primary_due()` false, enabled True | `hybrid_fallback` | `paused` |
| Primary `health()` unavailable | skipped before streaming | `hybrid_fallback` | `not_ready` |
| Failure before the first word | `_primary_failed()` then local answers | `hybrid_fallback` | from the error, below |
| Failure after the first word | error raised to the turn, no fallback | `online`, `failed` | NULL |
| `ContentRefused` | re-raised, no fallback | `online`, `completed` + `guardrail_output=refused` | NULL |

Reason from the failure (`telemetry/constants.py::reason_for`; the providers raise only `LLM_UNAVAILABLE` and
`LLM_TIMEOUT` plus the hybrid's own `FIRST_WORD_TIMEOUT`, `EMPTY_ANSWER`, `NO_ANSWER`):

| Failure | reason |
|---|---|
| `TimeoutError`, `LLM_TIMEOUT`, `FIRST_WORD_TIMEOUT` | `timeout` |
| `EMPTY_ANSWER`, `NO_ANSWER` | `empty` |
| `LLM_UNAVAILABLE` whose hint is `NOT_REACHABLE`'s (connect error / timeout to the gateway) | `network` |
| `LLM_UNAVAILABLE` with `retry_after_s is not None` and not "token refused" (402/413/429) | `limit_refused` |
| any other (401/403 token, 5xx, bad stream) | `upstream_error` |

(The hint equality is pinned by a test against the provider's constant.) A cold Ollama start that fails after an
online failure is still `hybrid_fallback` (the online attempt happened) with `status=failed`, `failed_stage=streaming`.
`answered_by` comes from `Completed.online`/`Completed.model`, never from the switch.

The hybrid layer exposes none of this to `TurnService`, so hooks in the hybrid class note the path on the turn's probe
(a registry keyed by the `turn_id` context var that is already set). Duplicate logging: the provider's WARNINGs for a
failure the hybrid layer then reports become DEBUG when a hybrid wraps it (the hybrid owns the WARNING).

## 4. Memory flow

Learned memories are not injected by id. `store.profile_for_prompt()` merges active `student_memory` rows into the
profile; `student_context()` turns them into text that only the **online** prompt carries (`StudentContext.offline()`
keeps a style reminder only) and only when `profile.agreed_to_personal`. Extraction: `MemoryService` jobs, events
`memory.job_finished` (`accepted`, `rejected`) / `memory.job_failed`.

Assumptions:

* `turn_memory_used` = memories read by `profile_for_prompt` (a hook reports `(memory_id, value)` to the probe)
  whose value text occurs in the exact messages sent to the model. Local-answered turns record 0; turns that never
  reached a model record NULL.
* `memory_chars` = characters of the matched values.

## 5. History

`TurnService._earlier()` reads previous turns; `_prompt()` keeps the last N completed exchanges
(`context.history_turns`, online `context.online.history_turns`) and trims older answers
(`history_answer_max_chars`). A hook at the end of `_prompt()` reports the included turn ids (ids only);
`history_truncated` = an included answer was cut by the limit.

## 6. Profiles and sessions

`ProfileService.create/update/delete/answer_privacy`, `SessionService.create/delete`. They log nothing today; hooks add
`profile.created|updated|deleted|privacy_changed` (field **names** only) and `session.created`. `sessions` rows in
`telemetry.db` come from `session.created`.

## 7. Value availability

| Column | Source | Notes |
|---|---|---|
| `started_ms` | `time.time()` in the `start()` hook | measured |
| `ttft_ms`, `total_ms` | `TurnRecord` (clock starts at `start()`) | measured |
| tokens, `cache_hit_tokens` | provider `UsageReport` | `cache_hit_tokens` NULL when not reported |
| `prefill_ms`, `load_ms` | Ollama only | NULL for online |
| `generation_ms` | online: derived `total_ms - ttft_ms`; local: measured | |
| `tokens_per_sec` | `completion_tokens / generation_ms` | derived |
| `top1_distance` | best `Passage.distance` found | NULL when nothing found |
| `model_chain` | hybrid ids `primary|fallback` actually tried | from the path |
| cost | `pricing.toml` x tokens at query time | NULL on a missing price |

## 8. Hooks

Listed (and kept current) in `REMOVAL.md`.

## 9. Deferred

Since the sync update (REPORT §14) telemetry also uploads to Supabase, and an installed app never keeps `trace.db` text.
At-rest encryption of `trace.db` and per-profile consent for trace capture are follow-ups. No new profile field or
consent UI. The only existing privacy flag (`PrivacyAnswer.choice`) governs what is sent *online*, not local collection;
the existing rule that a strong crisis message is not kept (D-15) **is** honoured: the trace stores the placeholder
instead of the student's words for such turns.
