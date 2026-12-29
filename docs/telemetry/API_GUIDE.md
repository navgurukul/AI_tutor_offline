# Telemetry API guide

Everything the app records about itself, readable over HTTP, on this computer only.

## What it is for, and who calls it

| Who | Why |
|---|---|
| A developer or the team lead | "How fast are answers? How often does the online model fail, and why? Who is using the tutor, and when?" |
| Someone debugging one bad answer | `GET /turns/{id}?include_trace=true` gives the exact question, prompt, passages and answer; `debug.log` gives the stages |
| A dashboard or a script | `/metrics` + `/timeseries` draw any chart; `/export` takes a copy away |

The UI does not call it. Nothing is sent anywhere: the data is in `telemetry.db` and `trace.db` beside `tutor.db`.

* Base path: `/api/v2/telemetry`. Present only when the profile has `[telemetry] enabled = true`.
* Loopback only: a request from another machine gets `403 LOOPBACK_ONLY`.
* Interactive reference: `/docs` (not served in a packaged build). The same paths are in `docs/architecture/openapi.yaml`.

## Routes

| Route | Purpose |
|---|---|
| `GET /metrics` | The catalog of metric ids for `/timeseries`: label, unit, aggregation, meaning |
| `GET /overview` | Headline numbers for a window |
| `GET /timeseries` | One metric over time, bucketed, optionally split by mode, model or profile |
| `GET /turns`, `GET /turns/{turn_id}` | Every turn; one turn in full (retrieval hits, memory ids, events, cost, optionally the trace) |
| `GET /sessions`, `GET /sessions/{session_id}` | Per-chat analytics; a chat turn by turn |
| `GET /profiles`, `GET /profiles/{profile_id}` | Per-student analytics; patterns over time |
| `GET /health` | Is telemetry itself healthy |
| `GET /export?scope=redacted\|full` | A zip of every table as CSV plus a manifest |

Time parameters are UTC epoch milliseconds (`from` inclusive, `to` exclusive). Lists use cursor paging: pass the
previous page's `next_cursor` as `cursor`; it is `null` on the last page. Profiles are shown by id, never by name.

## Example

```
curl -s 'http://127.0.0.1:8765/api/v2/telemetry/overview'
```

(from a run of the real app with a scripted online model that failed once, four turns; ids are real, prices are demo
prices that are not any provider's)

```json
{"window":{"from_ms":0,"to_ms":1798102435444},"turns":4,"sessions":1,"profiles":1,"completed":4,"failed":0,
 "interrupted":0,"refused":0,"refused_requests":0,
 "fallbacks":{"total":2,"by_reason":{"network":1,"paused":1}},"error_rate":0.0,
 "tokens":{"prompt":3000,"completion":390,"cache_hit":600},
 "latency_ms":{"ttft_p50":193.0,"ttft_p95":217.8,"total_p50":193.5,"total_p95":218.6},
 "cost":{"billed_usd":0.000252,"shadow_usd":0.000954,"shadow_note":"estimated, not billed","unpriced_turns":0}}
```

```
curl -s 'http://127.0.0.1:8765/api/v2/telemetry/turns?limit=10'      # the four turns, newest first
```

| seq | mode | answered_by | online_attempted | fallback_reason | model | status |
|---|---|---|---|---|---|---|
| 4 | offline | local | false | | ollama:demo-local | completed |
| 3 | hybrid_fallback | local | false | paused | ollama:demo-local | completed |
| 2 | hybrid_fallback | local | true | network | ollama:demo-local | completed |
| 1 | online | online | true | | openai_compat:demo-online | completed |

Turn 4 was asked with the Online/Offline switch off. Turn 3 came right after the online failure, while the hybrid model
was pausing the online model. Turn 2 is the failure itself.

One turn, no text:

```
curl -s 'http://127.0.0.1:8765/api/v2/telemetry/turns/01a2a741a67571d48685e8bbb606777c'
```

```json
{"retrieval_hits":[{"rank":1,"chunk_id":"cbse-2026-g9-science:009","book_id":"cbse-2026-g9-science","distance":0.833,"sent_in_prompt":true},
                   {"rank":2,"chunk_id":"cbse-2026-g9-science:116","book_id":"cbse-2026-g9-science","distance":0.833,"sent_in_prompt":false}],
 "memory_ids":[],
 "events":[{"event_id":21,"ts_ms":1798102427253,"level":"WARNING","event":"llm.online_failed",
            "turn_id":"01a2a741a67571d48685e8bbb606777c","payload":{"chat_model":"openai_compat:demo-online","code":"LLM_UNAVAILABLE","before_first_word":true,"pause_s":60.0}}],
 "trace_status":{"captured":true,"skip_reason":null},"trace":null,
 "turn_id":"01a2a741a67571d48685e8bbb606777c","seq":2,"mode":"hybrid_fallback","answered_by":"local","online_attempted":1,
 "online_error_code":"LLM_UNAVAILABLE","fallback_reason":"network","model":"ollama:demo-local",
 "model_chain":"openai_compat:demo-online,ollama:demo-local","status":"completed","error_code":null,"failed_stage":null,
 "interaction":"learning_practice","template_set":"poc-v1","question_chars":29,"answer_chars":77,"history_messages":2,
 "passages_found":2,"passages_sent":1,"retrieval_ms":4,"top1_distance":0.833,"memories_injected":0,
 "prompt_tokens":700,"completion_tokens":90,"cache_hit_tokens":null,"ttft_ms":144,"prefill_ms":800,"generation_ms":4200,
 "load_ms":30,"total_ms":145,"tokens_per_sec":21.4,
 "cost":{"billed_usd":null,"shadow_usd":0.000318,"shadow_note":"estimated, not billed"}}
```

(abridged: the real response has every column, see below.) The exact text is a separate, gated request:

```
curl -s -H 'X-Admin-Token: <token>' 'http://127.0.0.1:8765/api/v2/telemetry/turns/<id>?include_trace=true'
```

returns the same body with `trace` filled: `student_query`, `response_text`, `llm_messages` (the exact system prompt,
history, memories and passages sent), `rag_chunks` (with `chunk_text` for chunks that were sent), `memories_used`,
`history_message_ids`, `template_set`, `model`, `model_params`, `finish_reason`, `raw_error`, `skip_reason`.

```
curl -s -w '\nHTTP %{http_code}\n' 'http://127.0.0.1:8765/api/v2/telemetry/turns/<id>?include_trace=true'    # no token
{"type":"urn:ai-tutor:error:admin-token-required","title":"Not allowed","status":403,"code":"ADMIN_TOKEN_REQUIRED",
 "detail":"This needs the header X-Admin-Token with the admin token.", ...}
HTTP 403
```

A chart:

```
curl -s 'http://127.0.0.1:8765/api/v2/telemetry/timeseries?metric=turns&bucket=hour&group_by=mode&from=1798095235575'
```

```json
{"metric":"turns","unit":"turns","bucket":"hour","group_by":"mode","from_ms":1798095235575,"to_ms":1798102435615,"fill":"null",
 "points":[{"t_ms":1798099200000,"value":2,"count":2,"group":"hybrid_fallback"},
           {"t_ms":1798099200000,"value":1,"count":1,"group":"offline"},
           {"t_ms":1798099200000,"value":1,"count":1,"group":"online"}, ...]}
```

(`t_ms` is the bucket start. Empty buckets are `value: null, count: 0` unless `fill=zero`.)

Health:

```json
{"status":"ok","enabled":true,"trace_capture":"all",
 "databases":{"telemetry":{"state":"ok","size_bytes":77824,"budget_bytes":209715200,"error":null},
              "trace":{"state":"ok","size_bytes":4096,"budget_bytes":524288000,"error":null}},
 "queue":{"depth":0,"capacity":2000,"dropped":{"debug":0,"info":0,"other":0},
          "written":{"turn":4,"session":4,"event":23,"trace":4},"write_errors":0},
 "retention":{"last_run":{"at_ms":1798101994039,"events_purged":0,"trace_purged":0,"freed_bytes":0},"interval_s":3600},
 "disk":{"free_mb":282880,"threshold_mb":200,"trace_paused":false}}
```

## What a turn row means

The row has one column per fact; each is described (and its "must be filled when" rule stated) in the OpenAPI schema
`TurnRow`, generated from `backend/src/ai_tutor/telemetry/columns.py`. The ones that need care:

* **`mode`** is what the provider really did, never the switch alone: `online` (the online model answered or was asked
  and said nothing yet), `hybrid_fallback` (the online model was due or asked, and the local one had to answer), `offline`
  (switch off, no online model set up, or no model was consulted at all, such as a fixed reply).
* **`answered_by`**: `online`, `local`, or `none` (a fixed reply, a refusal, or a failure before the first word). `model`
  is the model that answered, or `none`.
* **`fallback_reason`**: `network`, `limit_refused`, `timeout`, `empty`, `upstream_error`, `paused` (the online model was
  being skipped after a failure), `not_ready`.
* **`status`**: `completed` (the student got a reply, a guardrail's replacement included: see `guardrail_output`),
  `cancelled` (stopped, or accepted and never opened: `error_code` is `CANCELLED`), `failed` (`failed_stage` says how far
  it got: `accepted`, `retrieved` = failed before the first word, `streaming`, `done`).
* **Never a made-up zero.** A value that was not measured is `null`: `prefill_ms` and `load_ms` for online answers,
  tokens for a fixed reply, `retrieval_ms` when no search ran, `cache_hit_tokens` when the engine does not say.
* **Derived, not measured**: `generation_ms` for an online turn is `total_ms - ttft_ms`; `tokens_per_sec` is
  `completion_tokens * 1000 / generation_ms`; `history_messages` is 2 per exchange.

## Percentiles, counts and cost

* Percentile (one definition, in `views.py`): NULLs ignored, sorted, rank `q * (n - 1)`, linear interpolation between the
  two nearest values. Latency percentiles are over `completed` turns.
* Counts are defined in the `/overview` description. `refused` counts completed turns a guardrail refused or withdrew;
  `refused_requests` counts questions rejected before a turn existed (`turn.refused` events).
* Cost: `backend/src/ai_tutor/telemetry/pricing.toml` (or `[telemetry] pricing_file`) is read on every request. **No price
  is shipped**: without an entry for a model its cost is `null`, never 0. An online turn gets `billed_usd`; a local turn gets
  `shadow_usd`, priced as `[telemetry] shadow_model` would have billed it, always labelled "estimated, not billed".

## Errors

Errors are `application/problem+json` with a stable `code`, like the rest of the API.

| Status | `code` | When |
|---|---|---|
| 403 | `LOOPBACK_ONLY` | The caller is not on this computer |
| 403 | `ADMIN_TOKEN_REQUIRED` | `include_trace=true` without a matching `X-Admin-Token` (or with none set on a packaged install) |
| 404 | `TURN_NOT_FOUND`, `SESSION_NOT_FOUND`, `PROFILE_NOT_FOUND`, `TELEMETRY_DISABLED` | Unknown id; telemetry off |
| 422 | `VALIDATION_FAILED` | A bad value for an enum (`metric`, `bucket`, `group_by`, `fill`, `mode`, `status`, `answered_by`, `interaction`, `scope`): the message lists the valid values |
| 422 | `INVALID_RANGE`, `RANGE_TOO_LARGE`, `INVALID_CURSOR` | `from` after `to`; more than 5000 buckets; a cursor this API did not return |

## Privacy

* `telemetry.db`, the logs and every response without a token hold **no student text**: only ids, counts, lengths, timings,
  enums, model names, error codes and exception class names. They hold no folder path and no OS user name either: every
  string goes through `ai_tutor/common/path_redaction.py`, which keeps the part below the app (`backend\data\user-library.db`)
  or only the file name, and masks tokens.
* Text (the question, answer, prompt, memory values, passage text) is only in `trace.db`, the token-gated
  `include_trace=true` response and the `scope=full` export (through `tutor.db`'s chats, and `trace.db` in development).
* `trace_capture` defaults to `off`. An installed app is always `off`, whatever the profile or the environment says, and
  deletes text an earlier version kept (`trace.db` rows with text, `prompts.jsonl`, old exports). Development may opt in.
* `scope=full` needs no admin token, only to be called from this computer (loopback): it is the file the sync uploads. It never
  holds a token or key, and its logs are redacted.
* `AITUTOR_ADMIN_TOKEN` guards `include_trace=true`. Unset: allowed in development, refused (403) in a packaged build. It is
  compared in constant time and is never logged.
* A strong-crisis message is never kept: the trace stores the same placeholder the chat history does.
* `trace_capture` is `off | failures | all` (`[telemetry]`); a turn that was not captured says why in `skip_reason`
  (`mode_off`, `sampled_out`, `disk_low`, `not_run`). The packaged profile ships `off`.
* Deferred: encryption of `trace.db` at rest, and a per-profile consent for capture.
