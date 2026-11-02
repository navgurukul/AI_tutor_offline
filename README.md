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

Which engine runs, and how, is set by a profile in `backend/profiles/`: `dev.toml` (Ollama, the
default) or `test.toml` (a fake model, no Ollama needed). Pick one with `AITUTOR_PROFILE`, and
override a single value with a variable named after its key, such as
`AITUTOR__CHAT_MODEL__MODEL=qwen2.5:1.5b`.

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

### Windows test installer

`AITutor-Setup-<version>-<commit>.exe` installs everything on an offline Windows laptop: Python,
Ollama, the models and the UI. To build one, push a tag such as `installer-0.1.0-test1`; the
**Windows installer** workflow uploads the `.exe` and its `.bin`. A tag containing `lite` builds a
smaller variant that reuses the Ollama and chat model the POC installed. Test builds install
beside the POC without changing it. Building by hand, testing on the laptop and the build's
known limits are in [`packaging/installer/README.md`](packaging/installer/README.md).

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
student speaks, `backend/src/ai_tutor/speech/providers/sherpa/offline.py` decodes the audio since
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

### Hindi and Hinglish

The language control beside the voice control switches a student to Hindi. They can ask in Hindi,
Hinglish or English, by typing or by voice, and read the answer in Hindi. The chat model stays in
English: `backend/src/ai_tutor/tutor/hindi.py` translates on either side of it, and `hindi_glossary.json`
beside it corrects science words such as "current", so add a line there when a wrong word turns up.

From `backend/`, provision the two translation models. Until the converted models are published this
downloads HPLT's 616 MB once and converts them, with no PyTorch; `models/translation/` ends up with 171 MB:

```bash
uv run python -m ai_tutor.tools.fetch_translation_models
```

Dictation uses Chrome's Hindi pack, which installs when the student chooses Hindi. Until it is ready,
or in a browser without it, the backend takes the dictation with AI4Bharat's IndicConformer (MIT, int8,
pinned in `packaging/pins/stt-indic-conformer-model.json`). It has to be on the laptop already, so
provision it from `backend/` too (about 200 MB, once):

```bash
uv run python -m ai_tutor.tools.fetch_stt_model indic-conformer-int8
```

It loads with its first dictation and takes Canary's place in memory, and the next dictation in English
swaps them back, in under a second on an M1 Pro. Without its files the student is told to type.
To try it on a laptop that has the pack, put `VITE_HINDI_STT=backend` in `frontend/.env.development.local`,
which git ignores and only `pnpm dev` reads: every dictation in Hindi then goes to it. The **Dev** tab
shows which engine and model took the last dictation, and why.

There is no Hindi voice yet, so answers in Hindi are shown and not spoken. The translation models are
from the [HPLT project](https://hplt-project.org) (HPLT MT release v1.0, CC BY 4.0); ADR-0013 in the
architecture pack has the reasoning and the known limits, and 04 §9 the measurements.

### Offline Piper text-to-speech

Tutor answers are spoken with the local Piper `en_IN-indian_accent_60` voice. From `backend/`,
install the optional runtime and provision the matching `model.onnx` and `model.json` files with:

```bash
uv sync --all-extras --group dev
uv run python -m ai_tutor.tools.fetch_tts_model
```

The command downloads the pinned files only when missing, verifies their SHA-256 hashes, and
stores them where Piper is configured to load them. It needs network access on first setup; after
that, Piper loads the local files offline and backend startup never downloads the model. The model
directory is ignored by Git. Override the directory with
`AI_TUTOR_TTS_MODEL_DIR`, or set `AI_TUTOR_TTS_MODEL_PATH` and `AI_TUTOR_TTS_CONFIG_PATH`
individually. Existing files with failed integrity checks are left untouched; move those files
aside and rerun the command. Interrupted downloads remove their temporary files and can be retried.
TTS failures are reported in development speech metrics while tutor text remains available.

On macOS, `pnpm dev:borderless` starts Vite and opens its URL in Chrome app mode with an isolated
profile. Set `CHROME_BIN` if Chrome is installed at a non-standard path. On Windows, run
`pnpm dev` and open the printed URL in Chrome or Edge; Borderless app mode is currently macOS-only.
The Vite proxy preserves `API_TARGET` for tests and forwards WebSocket connections for STT.
