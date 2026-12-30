# Removing telemetry

Telemetry is one package plus thin hooks. This page lists every hook and the exact steps to take them out.
The steps were followed on a scratch branch and the baseline test suites were run afterwards (see
`REPORT.md`, "Removal check").

**Switching it off needs no removal in development.** Set `[telemetry] enabled = false` (or delete the section) and
nothing runs, no file is created and the telemetry routes do not exist; `sync = false` keeps telemetry but not the
upload. An installed app ignores both (and the environment): telemetry and sync are always on there. Remove the code
only if you want it gone.

## 1. Delete these

| Path | What it is |
|---|---|
| `backend/src/ai_tutor/telemetry/` | The package, its `tests/` and `pricing.toml` |
| `backend/src/ai_tutor/sync/` | The sync worker, its client, state and fake-server tests |
| `supabase/functions/telemetry-sync/`, `supabase/migrations/20261229120000_telemetry_sync.sql`, `supabase/migrations/20261230120000_telemetry_rows.sql`, `supabase/migrations/20261231120000_telemetry_sync_settings_per_device.sql`, `supabase/tests/`, the `[functions.telemetry-sync]` block of `supabase/config.toml`, and the "Telemetry sync" section and table rows of `supabase/README.md` | The cloud side. Deleting a migration file does not drop anything from a project that already ran it: drop the trigger `telemetry_sync_settings_new_device` on `tutor_devices` and its function `telemetry_sync_settings_for_new_device`, the views `telemetry_turns_by_laptop`, the functions `telemetry_begin`, `telemetry_apply_batch`, `telemetry_purge_profiles`, `telemetry_pk`, `telemetry_digest`, `telemetry_try_jsonb`, the tables `telemetry_turns`, `telemetry_sessions`, `telemetry_events`, `telemetry_retrieval_hits`, `telemetry_turn_memory_used`, `telemetry_sync_sources`, `telemetry_sync_settings` and `telemetry_sync_defaults`, and empty and delete the `telemetry` bucket there |
| `backend/src/ai_tutor/tools/cleanup_legacy_telemetry.py` and its test | The by-hand tool that lists (dry run) or deletes the old `telemetry.db` copies in the bucket |
| `docs/telemetry/` | These docs |
| `backend/conftest.py` | Only the block between `# Telemetry's event registry` and `registry.install()`, plus the `import os` it needed; keep the `_own_tutor_db` fixture |
| `backend/profiles/dev.toml`, `backend/profiles/reference-8gb.toml` | The `[telemetry]` section; and in `[logging]` the keys `debug_log`, `slow_ms` and the `quiet_routes` comment |

Runtime files that telemetry wrote can be deleted too: `telemetry.db*`, `trace.db*`, `device_id`, `purge.json`,
`sync_state.json` and `sync/` beside `tutor.db`, and `debug.log*` in the log directory. (`telemetry.db` also holds the
sync's change queue: the tables `sync_queue` and `sync_meta` and the triggers named `sync_<table>_insert`, `_update`
and `_delete`, added by the migration `store.add_sync_queue`. They live inside the telemetry package and go with it. To
stop syncing while keeping telemetry, set `sync = false`; the queue then stays small, one entry per changed row.
`docs/architecture/openapi.yaml` also has the
`/api/v2/telemetry/*` paths, tag `telemetry`, and the `Telemetry*` schemas: delete those.)

**Keep `backend/src/ai_tutor/common/path_redaction.py`.** It is a privacy fix, not telemetry: `api/telemetry/logs.py`
(`_Handoff.prepare`) and `api/main.py` (`redact_path` for `log_dir` and `db_path`) use it so no log line holds a folder path,
user name or token. Removing telemetry does not change that.

## 2. Remove each hook

Every hook is a one-line call marked `# telemetry-hook` (`grep -rn telemetry-hook backend/src`). Delete the
marked line **and** the `from ai_tutor.telemetry import ...` line in the same file. Where a hook is more than one
line, the table says what to restore.

| File | Hook(s) | To remove |
|---|---|---|
| `api/main.py` | `lifecycle.start(...)`, `telemetry.wrap(...)`, `sync_worker = sync.start(telemetry)`, `sync_worker.stop()`, the `from ai_tutor import sync` import, `app.state.telemetry = ...`, `telemetry.stop()`, `"telemetry"` in the state names to delete, `include_router(telemetry_api.router)`, the `tutor_db_path` import | Delete those lines; `turn_log = FileTurnLog(...)` stays; the `from ai_tutor.composition.build import build_speech_service` import goes back without `tutor_db_path`. Keep the `redact_path` calls |
| `api/middleware/request_id.py` | in `_log`: the `matched = ...` line and the `if status == 404 ... else: level = http_policy.level_for(...)` block | Delete them; `_log` goes back to computing `route` and `duration_ms` and logging at the `level` it was given |
| `api/telemetry/turns.py` | `record(self, turn, extra=None)` and the `if runtime.state.enabled:` block | Restore `def record(self, turn: TurnRecord) -> None:` and log `"turn.completed"` unconditionally |
| `api/telemetry/logs.py` | the `LoggingSettings` fields added after `slow_total_ms` and their checks in `__post_init__`; `_Floor` and `_FloorFilter`; the debug-log handler block and `floor` in `configure_logging`; `settings.log_file` (use `LOG_FILE`); the `device_id` fallback in `_ContextIds`; the `exc_text` redaction in `_Handoff.prepare` (keep the `redact_text`/`redact_value` calls there: they are the path and token redaction) | Delete each; the file returns to its `dev` version, plus the redaction |
| `common/logs.py` | `device_id` (variable and entry in `CONTEXT_IDS`), `event_policy`, the `if event_policy ...` block, `level: int \| None = None` | Restore `level: int = logging.INFO` and drop the block |
| `tutor/turns.py` | `hooks.turn_begin`, `hooks.turn_accepted`, `hooks.turn_retrieved`, `hooks.turn_finished`, `hooks.prompt_built`, `hooks.prompt_timing` | Delete the calls |
| `tutor/profiles.py` | `hooks.profile_created`, `hooks.profile_updated`, `hooks.privacy_changed`, `hooks.profile_deleted` (which also deletes the profile's telemetry: `telemetry/purge.py`) | Delete the calls; in `update` return the store call directly again (`updated = ...` / `return updated` becomes `return ...`); in `answer_privacy` likewise |
| `tutor/sessions.py` | `hooks.session_created`, `hooks.session_deleted` | Delete the calls |
| `tutor/memory/service.py` | `profile_id=` / `turn_id=` arguments on `memory.job_finished` and `memory.job_failed` | Delete those arguments |
| `storage/providers/sqlite/tutor.py` | `hooks.profile_memories(...)` | Delete the call |
| `ingestion/service.py` | `hooks.ingestion_finished(job)` | Delete the call |
| `api/routes/v1/speech.py` | `hooks.stt_finished(...)`, two `hooks.tts_finished(...)` calls (a failed and a successful synthesis) | Delete the calls |
| `llm/providers/hybrid/chat.py` | `hooks.hybrid_owns_failures`, `hooks.llm_attempt`, `hooks.llm_online_failed` (3), `hooks.llm_first_word`, `hooks.llm_skipped` and `hooks.llm_local_attempt`, the `NOT_SET_UP_HINT` import | Delete the calls. In `stream()` put the condition back to `if self._primary_due() and (await self._primary.health()).status != "unavailable":` and delete the `due`/`primary_health` lines and the `if not due: ... elif ...` block before the fallback |

## 3. Check

```
cd backend
uv run pytest -q          # the same results as before the feature
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test
```

`grep -rn "ai_tutor.telemetry\|telemetry-hook" backend/src` must print nothing. (`backend/src/ai_tutor/api/telemetry/`
is the older logging package that shares the name; it stays, and after step 2 it no longer imports the new one.)
