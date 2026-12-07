# AI Tutor API v2: profiles, chats and answers

This covers everything a chat frontend needs. All paths are under `/api/v2`. The running backend also serves a generated schema at `/docs` (Swagger UI) and `/openapi.json`.

## The flow

1. **Create a profile** once per student with `POST /profiles`, sending a name and a class. Keep the `profile_id` it returns.
2. **Start a new chat.** Don't call anything when the student presses "New chat". When they send the first question, call `POST /profiles/{profile_id}/turns`. The backend creates the chat at that point. The first stream event, `turn.started`, carries the new `session_id` and `new_session: true`.
3. **Ask the next questions in that chat** with `POST /profiles/{profile_id}/sessions/{session_id}/turns`.
4. Each question and its answer make one **turn**, which has its own `turn_id`.

For follow-ups in an existing chat, the prompt includes the immediately preceding turn's
question and answer, even after a backend restart. History is empty for a new chat or if the
previous turn failed, was cancelled, or has no answer. Older turns are not included, and
textbook retrieval still searches only the latest question. No client-supplied history is needed.

`subject` is optional everywhere. Leaving it out, sending `null`, or sending `""` all mean any subject: the tutor searches every book for the student's class.

When you do send a subject, the backend stores it in the library's format: lowercase, words joined by `-`. For example, `"Social Science"`, `"social_science"` and `"social-science"` all become `social-science`. Only letters, digits, spaces, `_` and `-` are allowed, up to 80 characters; anything else returns 422 `VALIDATION_FAILED`. If no passage in that subject is close enough to the question (for example, no books in that subject yet), the search is repeated across all subjects for the class.

`sources` is empty when no passage is close enough to the question (cosine distance above the server's `max_distance`, 0.17 in the dev profile) or when there are no books for the student's class. The tutor then answers without textbook context. `POST /api/v1/rag/retrieve` uses the same cutoff and passage count unless the request sets `k` or `max_distance`, so it shows exactly what a question would retrieve.

## Conventions

| Topic | Rule |
| --- | --- |
| IDs | `profile_id`, `session_id` and `turn_id` are 32 lowercase hex characters, for example `01a1304d4b95740e91424ac7f7dbbd39`. They are time-ordered UUIDv7 values. Only the server creates them. |
| Timestamps | ISO 8601 in UTC, for example `2026-10-13T05:59:01.123456Z`. |
| Class | An integer from 6 to 12. Requests can send it as `class_level` or `class`. Responses always use `class_level`. |
| Unknown fields | Request bodies with fields the API doesn't know get a 422. |
| Paging | List endpoints take `?limit=` (1–100, default 50) and `?offset=` (default 0), and return `has_more`. |
| Errors | Errors use `application/problem+json`; see [Errors](#errors). Branch on `code`, never on the text. |
| Request id | Every response has an `x-request-id` header. Include it in bug reports. |

---

## Profiles

### Profile object

| Field | Type | Meaning |
| --- | --- | --- |
| `profile_id` | string (hex id) | The student's id. Every other path uses it. |
| `name` | string, 1–40 chars | Trimmed. Unique on the device, ignoring case. |
| `class_level` | int 6–12 | The student's class. |
| `avatar` | string or null | An avatar key the app knows, such as `owl`. It is not an image. |
| `interests` | list of strings | Durable active interests, oldest first, up to 8 items. Manual values and chat-learned persistent interests share this list. |
| `hobbies` | list of strings | Compatibility field. The API merges interests and hobbies into the unified interest store; it currently returns this field as an empty list. |
| `favourite_games` | list of strings | Favourite games, up to 8 items. Stored as active `interest` rows in the `gaming` domain. |
| `movie_preferences` | list of strings | Movie and TV preferences, up to 8 items, in the `movies_tv` domain. |
| `preferences_status` | object | Whether the profile has enough onboarding values. |
| `explain_style` | `"short"` / `"steps"` / null | One-valued preference; chat or manual updates replace it in place. |
| `onboarded_at` | timestamp or null | When the first-chat questions were completed or skipped. |
| `notes` | list of strings | Active persistent notes, oldest first, up to 6 items. |
| `created_at` | timestamp | |
| `updated_at` | timestamp | |

### `POST /profiles`: create a profile → `201`

```json
{ "name": "Asha", "class": 9, "avatar": "owl" }
```

`avatar` is optional. Returns the Profile object and a `Location` header.
Errors: `409 PROFILE_NAME_TAKEN`, `422 VALIDATION_FAILED`.

### `GET /profiles`: list profiles → `200`

Oldest first, so the order stays stable in a profile picker.

```json
{ "profiles": [ { "profile_id": "…", "name": "Asha", "class_level": 9, "avatar": "owl",
                  "created_at": "…", "updated_at": "…" } ],
  "has_more": false }
```

### `GET /profiles/{profile_id}` → `200` Profile

Errors: `404 PROFILE_NOT_FOUND`.

### `PATCH /profiles/{profile_id}`: edit → `200` Profile

Send only the fields that change. `name` and `class` cannot be `null`. `"avatar": null` removes the avatar. A new class applies to chats started after the change; existing chats keep their class.

Personalisation fields are stored in `student_memory`, not by copying values directly into
legacy profile columns:

- A sent interests, hobbies, game, movie, note or style field is diffed by exact normalized value.
- Manual removal marks the matching row deleted, preserving it as an extraction blocklist.
- Re-adding a removed value restores it as active and sets it to `created_by='user'`.
- Interests and hobbies are unified in `interests` when returned; hobby-only patches append
  to existing interests rather than replacing them.
- `favourite_games` and `movie_preferences` remain separate response fields and use their
  fixed domains.
- Chat-learned active persistent rows are included in reads automatically.

```json
{ "class": 10 }
```

Errors: `404 PROFILE_NOT_FOUND`, `409 PROFILE_NAME_TAKEN`, `422 VALIDATION_FAILED`.

### `DELETE /profiles/{profile_id}` → `204`

Deletes the profile along with all its chats and turns. Errors: `404 PROFILE_NOT_FOUND`.

---

## Sessions (chats)

### Session object

| Field | Type | Meaning |
| --- | --- | --- |
| `session_id` | string (hex id) | The chat's id. |
| `profile_id` | string (hex id) | The profile that owns the chat. |
| `class_level` | int 6–12 | The profile's class when the chat began. |
| `subject` | string or null | Library format, for example `science` or `social-science`. `null` means any subject. |
| `language` | string | A BCP 47 tag. Default `en-IN`. |
| `title` | string or null | The first question, up to 120 chars, unless the chat was renamed. Show it in the chat list. |
| `turn_count` | int | The number of questions asked in this chat. |
| `created_at` | timestamp | |
| `updated_at` | timestamp | Time of the last activity, either a question or an edit. Lists sort by this. |

### `GET /profiles/{profile_id}/sessions`: chat list → `200`

Most recently active first.

```json
{ "sessions": [ { "session_id": "…", "profile_id": "…", "class_level": 9, "subject": null,
                  "language": "en-IN", "title": "What is inertia?", "turn_count": 3,
                  "created_at": "…", "updated_at": "…" } ],
  "has_more": false }
```

Errors: `404 PROFILE_NOT_FOUND`.

### `POST /profiles/{profile_id}/sessions`: create an empty chat → `201` Session

**This call is optional.** Normally you start a chat by sending its first question to `POST /profiles/{profile_id}/turns`. Every body field is optional; send `{}` to use the defaults.

```json
{ "subject": "science", "language": "en-IN", "title": "Physics revision" }
```

### `GET /profiles/{profile_id}/sessions/{session_id}` → `200` Session

Errors: `404 PROFILE_NOT_FOUND`, or `404 SESSION_NOT_FOUND`. The second is also returned when the chat belongs to another profile.

### `PATCH /profiles/{profile_id}/sessions/{session_id}` → `200` Session

Send only the fields that change. `"subject": null` (or `""`) opens the chat to any subject, starting with the next question. `"title": null` clears the title. Existing turns are kept.

```json
{ "title": "Motion and forces" }
```

### `DELETE /profiles/{profile_id}/sessions/{session_id}` → `204`

Deletes one chat and its turns.

### `DELETE /profiles/{profile_id}/sessions` → `204`

Deletes all of the profile's chats. The profile itself stays.

---

## Turns (asking a question)

### Request body (both ask endpoints)

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `question` | string, 1–1000 chars, not only spaces | yes | The student's question. |
| `input_mode` | `"text"` or `"voice"` | no, default `"text"` | How the student entered the question. |
| `subject` | string, null, or omit it | no | In a new chat, this becomes the chat's subject. In an existing chat, it applies to this one question only. Leave it out, or send `null` or `""`, to use the chat's subject, or any subject if the chat has none. |

```json
{ "question": "What is inertia?", "input_mode": "text" }
```

### `POST /profiles/{profile_id}/turns`: first question of a new chat

Creates the chat and answers the question. If the question fails before the answer starts (for example, the model is down), no chat is created.

### `POST /profiles/{profile_id}/sessions/{session_id}/turns`: ask in an existing chat

### Response: a Server-Sent Events stream (the default)

The response is `200` with `Content-Type: text/event-stream`. Events arrive in this order:

```
id: 1
event: turn.started
data: {"turn_id":"…","session_id":"…","profile_id":"…","seq":1,"subject":null,"class_level":9,"new_session":true,"model":"…","created_at":"…"}

id: 2
event: retrieval.completed
data: {"sources":[ …Source… ],"context_chars":2140,"retrieval_ms":85,"follow_up":false}

id: 3
event: answer.delta
data: {"text":"Inertia is "}

… more answer.delta …

id: 9
event: answer.completed
data: {"turn_id":"…","answer":"Inertia is …","finish_reason":"stop","usage":{"prompt_tokens":203,"completion_tokens":48},"timings":{"retrieval_ms":85,"prefill_ms":310,"ttft_ms":420,"total_ms":2900}}
```

| Event | `data` fields |
| --- | --- |
| `turn.started` | `turn_id`; `session_id`; `profile_id`; `seq`, the question's position in the chat (1, 2, 3…); `subject`, where null means any; `class_level`; `new_session`, true when this question created the chat, in which case save the `session_id`; `model`; `created_at` |
| `retrieval.completed` | `sources`, a list of Source objects; `context_chars`; `retrieval_ms`; `follow_up`, which is always false for now |
| `answer.delta` | `text`. Append it exactly as received; validated text is sent in word-sized pieces, including its original whitespace. |
| `answer.completed` | `turn_id`; `answer`, the full text, which should replace whatever was built from the deltas; `finish_reason`, either `stop` or `length` (the answer was cut at the length limit); `usage`; `timings` |
| `error` | A Problem object; see [Errors](#errors). The stream ends after it. |

Every stream ends with exactly one `answer.completed` or exactly one `error`.

**Stop button:** close the connection by aborting the fetch. The turn is saved with status `cancelled` and keeps the part of the answer it had produced.

**Note:** `EventSource` only supports GET. Read the stream with `fetch()` and a `ReadableStream` reader, or with a library such as `@microsoft/fetch-event-source`.

### Response: JSON (no streaming)

If you send `Accept: application/json`, the response is the finished Turn object (below), returned once the answer is complete. Errors come back as normal HTTP errors.

### `POST /profiles/{profile_id}/sessions/{session_id}/turns/{turn_id}/learn` → `200`

Joins the background memory job for a completed online turn. It does not create a job and it
does not make a second model request.

```json
{
  "learned": [
    { "kind": "interest", "text": "likes cricket" }
  ],
  "profile": {
    "profile_id": "…",
    "name": "Asha",
    "interests": ["likes cricket"],
    "hobbies": [],
    "notes": []
  }
}
```

The response keeps the existing `learned` and `profile` shape. `learned` contains only active,
persistent rows activated by that turn's job. It is currently limited to interest and note
compatibility items. Events, inferred rows, candidates, deleted/expired rows, and duplicate
memories from earlier turns are not returned.

If no job exists, the memory flag is off, or the turn is not completed, `learned` is `[]`.
If the job is pending or running, the route waits up to `memory.learn_wait_seconds` (10 seconds
in `dev.toml`). Timeout also returns `learned: []`; the worker remains running and can finish
later. Repeated `/learn` calls return the same learned items after a job is complete and never
enqueue extraction again.

### Errors before the stream starts (plain HTTP)

These come back as normal HTTP responses:

- `404 PROFILE_NOT_FOUND`
- `404 SESSION_NOT_FOUND`
- `409 TURN_IN_PROGRESS`: the device answers one question at a time, so wait for the current one to finish.
- `503 LLM_UNAVAILABLE`
- `422 VALIDATION_FAILED`

After the stream has started, errors arrive as the `error` event instead. Examples are `LLM_UNAVAILABLE`, `LLM_TIMEOUT`, `EMBEDDING_MODEL_UNAVAILABLE`, `INDEX_UNAVAILABLE` and `INTERNAL`.

### Turn object (history and JSON mode)

| Field | Type | Meaning |
| --- | --- | --- |
| `turn_id` | string (hex id) | |
| `session_id`, `profile_id` | string (hex id) | |
| `seq` | int ≥ 1 | The turn's position in the chat. |
| `question` | string | |
| `input_mode` | `"text"` / `"voice"` | |
| `subject` | string or null | The subject searched. Null means any subject. |
| `class_level` | int | |
| `status` | `"streaming"` / `"completed"` / `"cancelled"` / `"failed"` | |
| `answer` | string or null | The answer, or as much of it as was produced. |
| `finish_reason` | `"stop"` / `"length"` / null | |
| `error_code` | string or null | Why a failed turn failed. `INTERRUPTED` means the backend restarted during the answer. |
| `sources` | list of Source | The textbook passages the answer used. |
| `model` | string | |
| `usage` | `{prompt_tokens, completion_tokens}` or null | |
| `timings` | `{retrieval_ms, prefill_ms, ttft_ms, total_ms}` or null | |
| `created_at` | timestamp | |
| `completed_at` | timestamp or null | |

### Source object

| Field | Type | Meaning |
| --- | --- | --- |
| `book_id` | string | |
| `title` | string | The book's title. |
| `grade` | int | The class the book is for. |
| `subject` | string | |
| `chapter` | string or null | |
| `heading` | string | The section heading. |
| `page_start`, `page_end` | int | The pages to cite. |
| `library` | `"curated"` / `"student"` | Whether the book is built in or was uploaded by the student. |
| `distance` | float | Lower means more relevant. |

### `GET /profiles/{profile_id}/sessions/{session_id}/turns`: chat history → `200`

Oldest first, ready for rendering the conversation. The response is `{ "turns": [Turn…], "has_more": bool }`.

### `GET /profiles/{profile_id}/sessions/{session_id}/turns/{turn_id}` → `200` Turn

Errors: `404 TURN_NOT_FOUND`.

### `GET /profiles/{profile_id}/turns`: all of a profile's questions → `200`

Covers every chat, newest first. The response has the same shape as the chat history.

---

## Errors

Every error body, and the data of the stream's `error` event, has this shape:

```json
{
  "type": "urn:ai-tutor:error:session-not-found",
  "title": "Session not found",
  "status": 404,
  "code": "SESSION_NOT_FOUND",
  "detail": "Human-readable explanation.",
  "hint": "What the student can do, or null.",
  "request_id": "…"
}
```

Validation errors (422) also list each bad field, using the field name the client sent:

```json
{
  "type": "urn:ai-tutor:error:validation-failed",
  "title": "Request is not valid",
  "status": 422,
  "code": "VALIDATION_FAILED",
  "detail": "A field is missing or out of range.",
  "errors": [ { "field": "class", "message": "Input should be less than or equal to 12" } ]
}
```

| HTTP | `code` | When |
| --- | --- | --- |
| 404 | `PROFILE_NOT_FOUND` | The `profile_id` is unknown. |
| 404 | `SESSION_NOT_FOUND` | The chat is unknown, or belongs to another profile. |
| 404 | `TURN_NOT_FOUND` | The `turn_id` is not in that chat. |
| 409 | `PROFILE_NAME_TAKEN` | Another profile already has this name. |
| 409 | `TURN_IN_PROGRESS` | Another question is being answered. Retry when it ends. |
| 422 | `VALIDATION_FAILED` | A field is missing or invalid; see `errors`. |
| 500 | `INTERNAL` | A backend bug. Show the `hint` and log the `request_id`. |
| 503 | `LLM_UNAVAILABLE` | The AI model isn't running. |
| 503 | `EMBEDDING_MODEL_UNAVAILABLE`, `INDEX_UNAVAILABLE` | Textbook search isn't available. |
| 503 | `STORAGE_UNAVAILABLE` | The tutor database can't be opened. |
| 504 | `LLM_TIMEOUT` | The model took too long. |

---

## Endpoint summary

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v2/profiles` | Create a profile |
| GET | `/api/v2/profiles` | List profiles |
| GET | `/api/v2/profiles/{profile_id}` | Get a profile |
| PATCH | `/api/v2/profiles/{profile_id}` | Edit a profile |
| DELETE | `/api/v2/profiles/{profile_id}` | Delete a profile and its chats |
| GET | `/api/v2/profiles/{profile_id}/sessions` | List chats |
| POST | `/api/v2/profiles/{profile_id}/sessions` | Create an empty chat (optional) |
| DELETE | `/api/v2/profiles/{profile_id}/sessions` | Delete all chats |
| GET | `/api/v2/profiles/{profile_id}/sessions/{session_id}` | Get a chat |
| PATCH | `/api/v2/profiles/{profile_id}/sessions/{session_id}` | Rename a chat or change its subject |
| DELETE | `/api/v2/profiles/{profile_id}/sessions/{session_id}` | Delete a chat |
| POST | `/api/v2/profiles/{profile_id}/turns` | **Ask the first question (creates the chat)** |
| POST | `/api/v2/profiles/{profile_id}/sessions/{session_id}/turns` | **Ask in an existing chat** |
| GET | `/api/v2/profiles/{profile_id}/sessions/{session_id}/turns` | Chat history |
| GET | `/api/v2/profiles/{profile_id}/sessions/{session_id}/turns/{turn_id}` | One turn |
| GET | `/api/v2/profiles/{profile_id}/turns` | All of a profile's questions |

The speech (`/api/v1/speech/...`), library (`/api/v1/library/...`) and retrieval (`/api/v1/rag/...`) endpoints are unchanged and documented in `/docs`.
