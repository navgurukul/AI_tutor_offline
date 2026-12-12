# Offline AI Tutor

A voice-first AI tutor for CBSE students that runs entirely on a Windows laptop, with no internet
connection. Students ask questions by voice or text and get answers grounded in their textbooks,
using a local LLM (Ollama), on-device retrieval (SQLite + sqlite-vec) and on-device speech
(Chrome's on-device recognizer or sherpa-onnx STT, Piper TTS).

> **Status:** early scaffolding. Code is being ported from the POC component by component.

## Repository layout

| Path | What it holds |
|---|---|
| `backend/` | Python 3.12 `tutor-api` and its components (tutor, rag, ingestion, llm, speech, storage), the `textbook-ingest` library, build tools and profiles |
| `frontend/` | Tutor UI: React 19, Vite, TypeScript |
| `launcher/` | `AITutor.exe` process supervisor (Go) |
| `content/` | CBSE catalogue, evaluation gold sets and reports |
| `packaging/` | Version and hash pins, Windows installer, developer scripts |
| `docs/` | Architecture pack, ADRs and experiment write-ups |

Inside `backend/src/ai_tutor/`, code is organised by component, not by layer. Components talk to
each other only through their ports; engines live under each component's `providers/`.

## Getting started

Planned toolchain: [uv](https://docs.astral.sh/uv/), [pnpm](https://pnpm.io/),
[Go](https://go.dev/) and [Task](https://taskfile.dev/).

```bash
task setup   # install backend, frontend and launcher dependencies; fetch pinned dev models
task dev     # run tutor-api with backend/profiles/dev.toml and the Vite dev server
task test    # run all test suites
```

These commands arrive with the `Taskfile.yml`; they are not wired up yet.

### Backend today

Questions are answered by a local model through [Ollama](https://ollama.com), with the POC's
tutor prompt. The default development profile retrieves from the same local SQLite/E5 index
used by textbook uploads and the retrieval API. Upload a book matching the conversation's
grade and subject before asking textbook questions. The test profile uses six NCERT Class 9
Science sample passages and a fake chat model, so UI tests need neither model assets nor Ollama.
Sessions (create, list, read, update, delete, clear) and their turns (answer, list, read) are
real and kept in memory for the life of the backend process. Speech recognition runs on
sherpa-onnx with NeMo Canary in both development and shipped profiles
and speech synthesis uses the local Piper voice; the API stubs module retains legacy fixtures and the
STT sample-rate constant used by the speech routes. Every turn stage, retrieval, index search and
embedding call is logged with its latency to `backend/logs/backend.log` (see the architecture doc,
logging §3.3).

Which engine runs, and how, is set by a profile in `backend/profiles/`: `dev.toml` (the default)
or `test.toml` (a fake model, no Ollama needed). Pick one with `AITUTOR_PROFILE`, and override a
single value with a variable named after its key, such as
`AITUTOR__CHAT_MODEL__FALLBACK__MODEL=qwen2.5:1.5b`.

`dev.toml` answers with DeepSeek when the machine is online and with Ollama when it is not. It
uses DeepSeek only when a key is set (`export AITUTOR_LLM_API_KEY=sk-...`), so without one every
answer comes from Ollama. When DeepSeek fails or takes more than 4 s to start an answer, Ollama
answers that question, and DeepSeek is skipped for the next minute. `backend/logs/turns-backend.csv`
records which model wrote each answer.

### Student memory (online mode)

The development profile has memory extraction enabled, while the test profile leaves it
disabled. Completed turns answered by the online provider enqueue a profile-scoped background
job. Extraction does not delay the answer stream, run concurrently with the chat call, or run
for cancelled, failed, offline, or test-profile turns.

The SQLite tutor database stores durable profile data in `student_memory` and extraction
jobs in `memory_extraction_job`. Profile APIs read and edit the memory store while
preserving the existing profile response fields:

- `interests` and `hobbies` are unified interest rows and returned with the existing caps.
- `favourite_games` and `movie_preferences` are interest rows with fixed domains.
- `notes` are rows of kind `note`.
- `explain_style` is one preference row updated in place.

Active persistent memories appear in profile responses. Candidate, expired, deleted, event,
and inferred rows do not. Manual profile edits never place an LLM memory value back into the
chat prompt. Legacy profile columns remain frozen and are regenerated from memory only for
rollback.

After an answer is completed, `POST /api/v2/profiles/{profile_id}/sessions/{session_id}/turns/{turn_id}/learn`
joins the turn's existing extraction job. It waits up to `memory.learn_wait_seconds` (10 seconds
in the dev profile), but never starts a second extraction. A timeout returns the normal
`learned: []` response and the background job continues.

Relevant `[memory]` settings are `enabled`, `sweep_every_n_turns`, `max_attempts`,
`extractor_model`, `event_ttl_days`, `inferred_ttl_days`, `learn_wait_seconds`,
`quiet_seconds`, `max_calls_per_minute`, `max_calls_per_day`,
`refusal_backoff_seconds`, and `job_max_age_seconds`. Memory extraction uses the
`student-memory-domains-v1` lexicon and does not change the Supabase gateway.

```bash
ollama pull qwen3.5:2b-q4_K_M                                    # once; Ollama must be running
cd backend
uv sync --all-extras                                             # extras hold the engine libraries
uv run uvicorn ai_tutor.api.main:create_app --factory --reload   # http://localhost:8000/docs
uv run pytest                                                    # no Ollama needed
```

### Installing the backend step by step

1. **Prerequisites**: Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/),
   [Ollama](https://ollama.com/download) (running), and Node.js with pnpm for the frontend.
   Install [Tesseract](https://github.com/tesseract-ocr/tesseract) with English and Hindi data
   only if you need OCR for scanned PDFs.
2. **Chat model**: `ollama pull qwen3.5:2b-q4_K_M`.
3. **Python dependencies**, including the textbook ingestion library:

   ```bash
   cd backend
   uv sync --all-extras
   ```

   The ingestion library is not on PyPI. It ships in this repository as
   `backend/libs/textbook-ingest/textbook_ingest-1.0.0-py3-none-any.whl`, and
   `backend/pyproject.toml` points `textbook-ingest` at that file through `[tool.uv.sources]`.
   `uv sync` therefore installs it automatically. Check with
   `uv run python -c "import textbook_ingest; print('ok')"`. Without uv, use a Python 3.12 venv:

   ```bash
   cd backend
   pip install libs/textbook-ingest/textbook_ingest-1.0.0-py3-none-any.whl
   pip install -e ".[ollama]"            # pytest pytest-asyncio as well, to run the tests
   ```
4. **E5 ONNX embedding model**: from `backend`, run:

   ```bash
   uv run python -m ai_tutor.tools.fetch_rag_model
   ```

   This works in PowerShell, Git Bash, macOS and Linux. It downloads `model.onnx`,
   `tokenizer.json` and `config.json` into `backend/models/rag/embeddings/e5-small/`
   (about 465 MiB total), checks each file's size and SHA-256 against
   [`packaging/pins/rag-e5-model.json`](packaging/pins/rag-e5-model.json), and runs local
   ONNX CPU inference before reporting success. It uses the pinned
   `intfloat/multilingual-e5-small` revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`,
   not PyTorch weights or a locally converted graph. The final graph is at
   `backend/models/rag/embeddings/e5-small/model.onnx`.

   Valid existing files are reused without downloading. Failed or interrupted downloads
   remove temporary files and can be retried with the same command. Existing files with a
   different size or hash are not overwritten: move only the file named in the error aside,
   then rerun. This includes older/reformatted tokenizer or configuration files.
   `AITUTOR_EMBEDDING_MODEL_PATH` overrides the destination using the same path rules as
   the backend (relative paths are anchored to `backend`). The full `scripts/setup.sh`
   setup also runs this command. Internet is needed only for missing assets; runtime stays offline.
5. **Run** `uv run uvicorn ai_tutor.api.main:create_app --factory --reload`. Startup logs
   `embedding.warmed` once E5 has loaded. Install the runtime with ONNX Runtime and tokenizers;
   PyTorch is not a backend runtime dependency. A missing or incomplete model fails with
   `Incomplete E5 ONNX model at ...`, naming the missing file.

### Local RAG and textbook ingestion

`uv sync` installs the bundled `textbook-ingest` wheel as a declared local dependency, alongside
ONNX Runtime, tokenizers and sqlite-vec. The wheel is at
`backend/libs/textbook-ingest/textbook_ingest-1.0.0-py3-none-any.whl`.

The backend loads the pinned **intfloat/multilingual-e5-small ONNX model** from
`backend/models/rag/embeddings/e5-small`, on CPU, once per application. It validates
the tokenizer and E5 configuration before loading the local ONNX graph. Query and document
embeddings use `query: ` and `passage: ` prefixes, 512-token maximum input, mean pooling and
normalized 384-dimensional vectors. There is no runtime model download or substitute model.
Provision the complete ONNX snapshot with `uv run python -m ai_tutor.tools.fetch_rag_model`
from `backend` if model validation fails (see step 4 above). All downloaded model files are
ignored by Git; only the downloader and its size/hash pins are committed.

Optional environment settings:

| Variable | Default |
|---|---|
| `AITUTOR_EMBEDDING_MODEL_PATH` | `backend/models/rag/embeddings/e5-small` |
| `AITUTOR_DB_PATH` | `backend/data/user-library.db` |

Relative override paths are resolved against `backend`, not the shell working directory.
The SQLite database holds student books, vectors, embedding provenance, job snapshots and queued
PDF bytes. A database stamped with another model, an unverified populated index, or a previous
plain-SQLite vector fallback is rejected with instructions to back it up and rebuild.

The implemented API workflow (also available in FastAPI `/docs`):

1. `POST /api/v1/library/books`: multipart `file`, `grade` (8-12), `subject` (lowercase subject id),
   optional `title`. Accepts PDFs up to 80 MiB and 600 pages; returns **202** with `{job}` and a
   `Location` pointing to the job. PDF bytes are checked rather than trusting its extension.
2. `GET /api/v1/library/jobs/{job_id}`: poll `queued`, `validating`, `extracting`, `embedding`,
   `indexing`, then `done`, `failed` or `cancelled`. Failures contain a stable error code and detail.
   Job listing, SSE `/events`, and `POST .../cancel` are also implemented.
3. `POST /api/v1/rag/retrieve`: JSON such as
   `{"query":"How do plants make food?","grade":10,"subject":"science","k":4,"max_distance":0.9}`.
   Returns `{chunks: [...]}` with book, chapter, heading, page numbers, text and cosine distance.
4. `GET /api/v1/library/books` and `GET /api/v1/library/books/{book_id}` list/inspect books;
   `DELETE /api/v1/library/books/{book_id}` removes an indexed student book and its vectors.

Ingestion uses the wheel's `ingest_bytes`, `assess_fidelity` and `document_to_dict` APIs, rather
than reimplementing PDF extraction. The worker runs blocking extraction and batched embedding
off the API event loop; conversation and speech APIs are unchanged and remain available.
Books become searchable through one atomic index transaction. Duplicate uploads are detected by
SHA-256. One worker handles up to eight unfinished uploads; queued jobs resume after restart,
and interrupted running jobs fail explicitly so their PDFs can be uploaded again.

Current scope is **one backend process and the student library**. Curated-library composition,
the catalog, process-isolated ingestion timeouts and turn priority are not yet implemented. Conversation
retrieval runs off the event loop and shares the upload index; it does not substitute sample
passages when local retrieval fails. Cancellation is cooperative between processing phases/batches,
not an immediate interruption of PDF extraction. Shut down gracefully to finish the current
phase and clean up the worker. The default E5 distance threshold needs corpus-specific evaluation.
OCR needs separately installed Tesseract and Hindi/English language data; digital PDFs do not.
LaTeX OCR is disabled to avoid optional model downloads, and office formats are not accepted by
the upload endpoint. The copied download utility depends on external `registry` and benchmark
modules that are not in this repository; application inference does not import that utility.

`uv run pytest` includes real local-model loading, wheel-based PDF extraction and an end-to-end
offline API test. These tests require the bundled model snapshot; missing assets fail explicitly.

### Frontend today

The app opens on the Tutor Conversation screen and works by text: ask a question and watch the
answer stream in with the textbook pages it came from. Every conversation is Class 9 Science for
now; upload matching Class 9 Science books for the development profile. Offline speech input uses
Chrome's on-device recognizer when its language pack is installed, and otherwise NeMo Canary on
sherpa-onnx in the backend, which shows the words while the student speaks (see
[On-device Web Speech first](#on-device-web-speech-first) and
[NeMo Canary with live text](#nemo-canary-with-live-text)); choosing other grades and subjects
remains future work. With the backend running on port 8000:

```bash
cd frontend
pnpm install
pnpm dev          # http://127.0.0.1:5173 (or --port 5174), with /api proxied to the backend
pnpm dev:borderless # macOS: launch Chrome in app mode
pnpm test         # unit tests (Vitest)
pnpm e2e          # end-to-end in Chrome (Playwright)
```

`pnpm e2e` starts its own backend (on the test profile, so no Ollama) and UI on ports 8010 and
5180, so it never collides with the servers you develop with.

The API types in `frontend/src/api/types.gen.ts` are generated from
[`docs/architecture/openapi.yaml`](docs/architecture/openapi.yaml) by `pnpm gen:api`, which `dev`,
`build` and `typecheck` run first.

### Log viewer

[`frontend/public/log-viewer.html`](frontend/public/log-viewer.html) shows what the backend
logged:
- the latency numbers against their targets
- where each turn's time went
- warnings and errors
- runs compared side by side
- in development, the exact prompts

It is one file with no dependencies and no network access, and the build copies it next to the
UI. It works from wherever the app is deployed, from a checkout, or next to an unzipped support
bundle, and the backend doesn't need to be running.

To open it with the logs already loaded and followed live, start it from `backend/`:

```bash
uv run python -m ai_tutor.api.telemetry.viewer    # backend/logs, or AITUTOR_LOG_DIR; --log-dir DIR for another
```

The command serves the page and the log folder, read-only, on 127.0.0.1 and opens the browser.
It needs only the standard library, so it also runs on an installed laptop's bundled Python,
where it opens `C:\ProgramData\AITutor\logs`.

You can also double-click the file and choose a logs folder (a parent folder works too). Chrome
remembers the folder: if you allow it on every visit, the folder opens without asking next time.

### Test installers (Windows and Mac)

Push a tag such as `installer-0.1.0-test1`, and the **Installers** workflow
(`.github/workflows/installers.yml`) builds every platform's installer in one run:

- `AITutor-Setup-<version>-<commit>.exe` installs Python, Ollama and the UI on a Windows laptop,
  without admin rights; `-lite.exe` reuses the Ollama and chat model the POC installed. Test builds
  install beside the POC without changing it.
- `AITutor-Setup-<version>-<commit>-macos.pkg` (Apple silicon) and `-macos-intel.pkg` (Intel)
  install the same on a Mac with macOS 14 or later, also for one user without an administrator's
  password.

None carries the models: the first start downloads them. Building by hand, testing on the laptop
and each build's known limits are in [`packaging/installer/README.md`](packaging/installer/README.md)
(Windows) and [`packaging/macos/README.md`](packaging/macos/README.md) (Mac).

To run the installed app's start command against a checkout, with the UI from `pnpm build`:

```bash
cd backend
PACKAGED=1 WEB_DIR=../frontend/dist uv run python -m ai_tutor.api.serve   # UI and API on http://127.0.0.1:8756
```

## Documentation

Start with the [architecture pack](docs/architecture/AI%20Tutor%20Architecture.md), in particular
**07 · Project structure** for the layout and dependency rules.

## Contributing

- Branch from `dev` for features; open pull requests into `dev`.
- No model weights, databases or PDFs in git. They are pinned by URL and SHA-256 and fetched by tasks.


## Offline Sherpa STT and Borderless Chrome

The browser captures microphone audio through an AudioWorklet, converts it to 16 kHz mono PCM16,
and streams it over `/api/v1/speech/stt/stream` to the local Sherpa ONNX recognizer with Silero VAD.
The transcript returns to the editable question composer. Speech recognition runs locally after
its dependencies and model assets have been provisioned. Each WebSocket session appends timing and
audio metrics to `backend/logs/stt_latency.jsonl`; the log does not contain transcript text or
microphone audio. The configured single Uvicorn worker owns this file.

Both profiles use NeMo Canary-180M-Flash. From `backend/`, install the project dependencies and
provision and verify the model:

```bash
uv sync --all-extras --group dev
uv run python -m ai_tutor.tools.fetch_stt_model
uv run python -m ai_tutor.tools.check_environment
```

The model is stored under `backend/models/stt/canary-180m-flash-int8/`. Its pinned encoder,
decoder, `tokens.txt`, VAD model and generated manifest are verified on startup. The initial model
download needs network access; transcription runs locally. The environment checker verifies Python,
dependencies, configuration, manifest and pinned STT asset hashes before reporting speech readiness.

### NeMo Canary with live text

The application recognizes speech with NVIDIA's NeMo **Canary-180M-Flash** (CC-BY-4.0), int8,
as exported for sherpa-onnx and pinned in `packaging/pins/stt-canary-model.json`. From `backend/`,
provision it (about 210 MB, once) and check it:

```bash
uv run python -m ai_tutor.tools.fetch_stt_model canary-180m-flash-int8
uv run python -m ai_tutor.tools.check_environment
```

Canary is an offline model: it transcribes a clip, not a stream. To show the words while the
student speaks, `backend/src/ai_tutor/speech/providers/sherpa/canary.py` decodes the audio since
speech began again every 0.6 s or more (less often on a slower laptop, so it never falls behind
the microphone) and sends each result as a `partial`, so the WebSocket protocol and the UI are
unchanged. At a pause it decodes up to the end of speech, so the final transcript is ready when
the dictation ends after `vad_min_silence_ms` of silence. Speech after a short pause joins the
same decode, so a question with a pause in it is still one sentence; a window over 8 s is cut at
its quietest moment. The idea of decoding pieces while the student speaks comes from
[navgurukul/ella_tauri](https://github.com/navgurukul/ella_tauri), which runs the same model
through `transcribe.cpp`; so does padding each piece with half a second of silence.

Canary writes names it does not know as they sound ("Harapan",
"Mohendjo Daro", "Java Halda Nero" for Jawaharlal Nehru), sometimes capitalizes a question like a
title ("What Happened at…"), and in 1 of 24 synthetic tests dropped the opening words
("How did the"). Validate against consented student recordings before relying on synthetic voice
results.

### On-device Web Speech first

In Chrome, the app dictates with Chrome's own speech recognizer, held to the laptop with the Web
Speech API's `processLocally`, so the audio never leaves it. The backend's recognizer above,
Canary in the development profile, is the fallback. The choice is made in `frontend/src/features/voice/` (`onDeviceSpeech.ts`, `webSpeechCapture.ts` and
`useTranscriber.ts`), and the architecture doc explains it in 04 §5.4 and ADR-0012.

- Chrome's recognizer needs its language pack. Chrome has none for Indian English, so the app uses
  the `en-US` pack. The pack goes into the Chrome profile the app runs in: 25 MB of engine and
  194 MB of pack on disk. With `pnpm dev:borderless` that is the profile under `Offline AI Tutor`.
- When the pack is missing, the app installs it on the student's first click or key press, as
  Chrome only allows that from a gesture. The download needs the internet once; on a laptop that
  stays offline, the app keeps using Canary.
- After every Chrome restart, Chrome reports the pack as not installed again. The first click
  reinstates it from disk in milliseconds, with or without a network.
- Canary takes a dictation whenever Chrome's recognizer is not ready: while the pack downloads,
  in a browser without `processLocally`, or when the recognizer fails to start. If the recognizer
  fails partway through, Canary carries on after the words already heard, and every dictation
  until the app is reopened uses Canary.
- Chrome's recognizer does not stop at a pause. It stops at the second tap, after 10 s without new
  words, or at 30 s.

In development builds the browser console shows `[STT] engine` with the engine chosen for each
dictation and why, and the **Dev** tab at the top right shows it too, with the pack's state and the
models the backend runs. The backend never sees Chrome's dictations, so they are not in
`backend/logs/stt_latency.jsonl`. To try the Canary path in Chrome, start it with a fresh profile
while offline: the install fails and Canary takes over.

### Offline Piper text-to-speech

The AI Tutor uses the SPICOR Indian English Piper voice on macOS and in the Windows installer.
The existing Piper provider loads `model.onnx` with its matching `model.onnx.json` from
`backend/models/tts-spicor/` during local development and `models/tts-spicor/` in the installer.
Provisioning uses the fixed revision and SHA-256 hashes in `packaging/pins/tts-model.json`.
Synthesis runs locally after provisioning and does not download model files at startup.

From `backend/`, provision the pinned SPICOR model with:

```bash
uv sync --all-extras --group dev
uv run python -m ai_tutor.tools.fetch_tts_model
```

The command verifies the pinned files and downloads them when missing. It needs network access for
first-time setup; inference itself uses the local model. `AI_TUTOR_TTS_MODEL_DIR` may be set when
the SPICOR pair is installed outside the development default directory. The provider loads the
model once and reuses it for requests. TTS failures are reported in development speech metrics
while tutor text remains available.

On macOS, `pnpm dev:borderless` starts Vite and opens its URL in Chrome app mode with an isolated
profile. Set `CHROME_BIN` if Chrome is installed at a non-standard path. On Windows, run
`pnpm dev` and open the printed URL in Chrome or Edge; Borderless app mode is currently macOS-only.

On macOS the borderless window runs inside Chrome, so the Dock shows Chrome's icon. To get the MITRA
icon and name instead, install it once: in the borderless window, open the ⋮ menu and choose
**Install MITRA** (installing from this window keeps the app in its own Chrome profile, with its
microphone permission and speech pack). Chrome puts the app in `~/Applications/Chrome Apps.localized`,
and from then on `scripts/start.sh` opens it rather than the borderless window. The install belongs to
`http://127.0.0.1:5173`, so it only works with the dev server on that address and port.
The Vite proxy preserves `API_TARGET` for tests and forwards WebSocket connections for STT.
