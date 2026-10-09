# Offline AI Tutor

The current development application includes a React/Vite tutor UI and a local FastAPI speech
service. The STT path uses a pinned Indian-English Sherpa-ONNX streaming model with Silero VAD.
Tutor conversation responses are still stubbed; this setup guide covers running the current STT
slice, not features that have not been implemented.

> **Current STT architecture:** Browser / Borderless Chrome → microphone → AudioWorklet → 16 kHz
> mono PCM16 → WebSocket → FastAPI → Sherpa-ONNX + VAD → transcript.

## Repository layout

| Path | What it holds |
|---|---|
| `backend/` | Python 3.12 `tutor-api`, speech components, model setup and development tools |
| `frontend/` | Tutor UI: React, Vite and TypeScript |
| `launcher/` | Planned native application process supervisor |
| `content/` | CBSE catalogue, evaluation gold sets and reports |
| `packaging/` | Version and hash pins, Windows installer, developer scripts |
| `docs/` | Architecture pack, ADRs and implementation notes |

Inside `backend/src/ai_tutor/`, code is organised by component. Components communicate through
ports; engine-specific code lives under each component's `providers/`.

## Prerequisites

The repository does not specify a minimum macOS or Windows release. Use a currently supported
desktop version for which Python, Node.js, Chrome (when needed), and the Sherpa-ONNX native runtime
are available.

### macOS

- Python **3.12.x**. `backend/pyproject.toml` permits Python 3.12 or newer, but the repository's
  environment checker currently requires exactly Python 3.12.
- Node.js **20.19 or newer in the 20.x line**, or **22.12 or newer**. These are the minimum ranges
  required by the Vite/Oxlint packages in the frontend lockfile.
- pnpm **9.x** is recommended; `frontend/pnpm-lock.yaml` uses lockfile format 9.0. The manifest
  does not pin a specific pnpm patch version.
- Git, for cloning the repository.
- Google Chrome is required by `pnpm dev:borderless` and the Playwright E2E script. It is optional
  for normal `pnpm dev` if you use another supported browser.
- `uv`, required for creating the backend environment, installing dependencies, and running model
  setup/validation commands.

### Windows

- Python **3.12.x**. The backend environment checker requires this exact minor version.
- Node.js **20.19 or newer in the 20.x line**, or **22.12 or newer**.
- pnpm **9.x** is recommended for the v9.0 lockfile. The project does not pin a specific pnpm
  patch version.
- Git, for cloning the repository.
- `uv`, required for backend environment and dependency setup.
- Chrome is optional for normal `pnpm dev` (open the printed local URL in Chrome or Edge). Chrome
  is required if you run the Playwright E2E script, which selects the installed Chrome channel.
- `pnpm dev:borderless` is **macOS-only**. The current implementation does not launch an app-mode
  Chrome window on Windows.

Install [Python 3.12](https://www.python.org/downloads/), [Node.js](https://nodejs.org/en/download/)
and [Git](https://git-scm.com/downloads) using their official installers. Install pnpm 9 using
npm, which is included with Node.js:

```bash
npm install --global pnpm@9
```

Install [Google Chrome](https://www.google.com/chrome/) if you plan to use macOS Borderless mode
or run E2E tests. Install `uv` using its official installer:

**macOS (Terminal):**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Close and reopen Terminal after installation if `uv` is not found.

**Windows (PowerShell):**

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Open a new PowerShell window after installation if `uv` is not found. `Go` and `Task` are not
required for the STT development workflow; `task dev` is not implemented.

## Clone the repository

The repository's configured origin is `https://github.com/navgurukul/AI_tutor_offline.git`.
Clone it and check out the requested branch:

```bash
git clone https://github.com/navgurukul/AI_tutor_offline.git
cd AI_tutor_offline
git checkout OAT_Shyam_OfflineAI
```

## Backend setup and STT model

The backend uses `uv`; it is the supported environment and dependency manager for this setup. From the repository root, enter `backend/` and install the development dependencies with Python
3.12:

```bash
cd backend
uv sync --python 3.12 --group dev
```

`uv sync` creates `backend/.venv` and installs the locked backend packages. The STT model is
downloaded separately during setup; it is not downloaded automatically when the server starts.

### Local RAG and textbook ingestion

`uv sync` installs the bundled `textbook-ingest` wheel as a declared local dependency, alongside
Sentence-Transformers and sqlite-vec. Keep the wheel in
`backend/src/ai_tutor/rag/providers/textbook_ingest-1.0.0-py3-none-any.whl`.

The backend loads **intfloat/multilingual-e5-small** from
`backend/src/ai_tutor/rag/models/embeddings/e5-small`, on CPU, once per application. It checks the
tokenizer, weights, Sentence-Transformers modules and E5 configuration before loading with
`local_files_only=True` and `trust_remote_code=False`. Query and document embeddings use `query: `
and `passage: ` prefixes, 512-token maximum input and normalized 384-dimensional vectors.
There is no runtime model download or substitute model. Restore the complete snapshot if model
validation fails; model assets are ignored by Git and must be supplied separately.

Optional environment settings:

| Variable | Default |
|---|---|
| `AITUTOR_EMBEDDING_MODEL_PATH` | Bundled E5 directory above |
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
the catalog, LLM-grounded conversation replacement, process-isolated ingestion timeouts and turn
priority are not yet implemented. Cancellation is cooperative between processing phases/batches,
not an immediate interruption of PDF extraction. Shut down gracefully to finish the current
phase and clean up the worker. The default E5 distance threshold needs corpus-specific evaluation.
OCR needs separately installed Tesseract and Hindi/English language data; digital PDFs do not.
LaTeX OCR is disabled to avoid optional model downloads, and office formats are not accepted by
the upload endpoint. The copied download utility depends on external `registry` and benchmark
modules that are not in this repository; application inference does not import that utility.

The required model is the pinned `indian-english-zipformer-int8` Indian-English streaming model
with Silero VAD. The setup tool reads `packaging/pins/stt-model.json`, downloads the exact pinned
assets, verifies their size and SHA-256, and writes a manifest. It places them in:

```text
backend/models/stt/indian-english-zipformer-int8/
```

Required files:

- `encoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx`
- `decoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx`
- `joiner-epoch-10-avg-5-chunk-64-left-256.int8.onnx`
- `tokens.txt`
- `silero_vad.onnx`
- `model-manifest.json` (generated and verified by the setup tool)

Run the model setup and environment check from `backend/`:

```bash
uv run python -m ai_tutor.tools.fetch_stt_model
uv run python -m ai_tutor.tools.check_environment
```

The model is required for STT but is excluded from Git because it is a binary model asset. A fresh
machine must download/setup the model before starting STT. Internet access is needed for this
initial model download.

The environment check verifies Python 3.12, required backend packages, the speech configuration,
model files, pinned model revision and model file hashes. It exits with an error if setup is
incomplete.

## Run the application

Keep both terminals open while using the tutor. Start the backend first.

### Terminal 1 — Backend

**macOS (Terminal):**

```bash
cd backend
uv sync --python 3.12 --group dev
uv run python -m ai_tutor.tools.fetch_stt_model
uv run python -m ai_tutor.tools.check_environment
source .venv/bin/activate
uvicorn --app-dir src ai_tutor.api.main:create_app --factory --reload
```

**Windows (PowerShell):**

```powershell
cd backend
uv sync --python 3.12 --group dev
uv run python -m ai_tutor.tools.fetch_stt_model
uv run python -m ai_tutor.tools.check_environment
.\.venv\Scripts\Activate.ps1
uvicorn --app-dir src ai_tutor.api.main:create_app --factory --reload
```

Model setup and environment validation only need to be repeated when setting up a fresh machine
or changing the pinned model/dependencies. The final command runs the API at
`http://127.0.0.1:8000`; the API docs are at `http://127.0.0.1:8000/docs`.

### Terminal 2 — Frontend

In a second terminal, from the repository root:

```bash
cd frontend
pnpm install
```

**macOS (Terminal), preferred — Borderless Chrome app mode:**

```bash
pnpm dev:borderless
```

This starts Vite, waits for it to be ready, then opens its URL in Google Chrome app mode with an
isolated Chrome profile. If Chrome is installed somewhere non-standard, set `CHROME_BIN` to its
executable path before running the command.

**Windows (PowerShell) or macOS fallback — normal Vite server:**

```bash
pnpm dev
```

The normal command starts Vite at `http://127.0.0.1:5173`; open that URL yourself in Chrome, Edge,
or another supported browser. On Windows the Borderless launcher exits with a macOS-only message,
so use `pnpm dev` and open the URL manually.

The Vite server proxies `/api` and the speech WebSocket to the backend on port 8000. Both backend
and frontend terminals must remain running.

Frontend scripts available for development checks:

```bash
pnpm test   # Vitest unit tests
pnpm lint   # oxlint
pnpm build  # typecheck and production build
pnpm e2e    # Playwright E2E; starts backend and frontend itself
```

`pnpm dev` and `pnpm build` generate `frontend/src/api/types.gen.ts` from
`docs/architecture/openapi.yaml` before starting/building the frontend.

## Verify STT

Open the tutor UI (the Borderless launcher opens it on macOS; otherwise browse to
`http://127.0.0.1:5173`). Select the microphone/Speak control and grant the browser microphone
permission when prompted. Speak a short phrase; the browser streams microphone audio to the
backend, and recognized speech should appear in the composer as an editable transcript.

Each STT WebSocket session appends a JSON record to
`backend/logs/stt_latency.jsonl`. The log contains session timing and aggregate audio metrics,
but no transcript text or microphone audio. The writer is designed for the documented single
Uvicorn worker; multi-worker deployments need separate per-process logs or a shared logging
service. The `backend/logs/` directory is generated at runtime and intentionally ignored by Git.

## Offline behavior and platform note

After dependencies and the pinned model have been installed, STT inference runs locally in
Sherpa-ONNX. No cloud STT API or internet connection is required for normal STT inference. Internet
access may be needed during initial Python/Node dependency installation and initial model setup.
The tutor response routes are currently stubs; this guide does not claim that LLM answering,
retrieval, or other unimplemented features work offline.

The code has Windows-oriented setup and a normal Vite workflow, but the implementation notes say
that Sherpa native wheels and DLL loading still need verification on both Windows and macOS. If
the environment check or backend startup fails on Windows due to Sherpa native runtime loading,
that platform limitation is not resolved by the frontend fallback.

## Troubleshooting

- **`uv: command not found`:** Install `uv` using the OS-specific commands above, then reopen the
  terminal so the installer-updated PATH is loaded.
- **`pnpm: command not found`:** Confirm Node.js/npm are installed, run `npm install --global
  pnpm@9`, then reopen the terminal.
- **Python version mismatch:** Install Python 3.12 and rerun `uv sync --python 3.12 --group dev`
  from `backend/`. The environment checker currently rejects non-3.12 Python.
- **Node version mismatch:** Install Node.js 20.19+ (20.x) or 22.12+ and reinstall frontend
  dependencies with `pnpm install` from `frontend/`.
- **Chrome not found:** `pnpm dev:borderless` is macOS-only and searches the standard Google
  Chrome app locations. Install Google Chrome or set `CHROME_BIN` to its executable path. For
  regular development, use `pnpm dev` and open the URL manually.
- **Microphone permission denied:** Allow microphone access for the local tutor site in the
  browser's site permissions, then reload and select Speak again. The page requests access after
  the user initiates capture.
- **STT model missing or invalid:** From `backend/`, run
  `uv run python -m ai_tutor.tools.fetch_stt_model`, then
  `uv run python -m ai_tutor.tools.check_environment`. The setup tool verifies the pinned hashes.
- **Backend not reachable:** Start the backend and wait for it to finish starting; check
  `http://127.0.0.1:8000/docs`. Keep it running while the frontend is open.
- **Port already in use:** Vite is configured for strict port 5173 and proxies to backend port
  8000. Stop the other process using the occupied port before starting this application.
- **Borderless launcher unavailable on Windows:** This is expected; use `pnpm dev` and open
  `http://127.0.0.1:5173` manually in Chrome or Edge.

## Documentation

Start with the [architecture pack](docs/architecture/AI%20Tutor%20Architecture.md), in particular
**07 · Project structure** for the layout and dependency rules. The
[STT implementation note](docs/implementation/speech-foundation-plan.md) records the current
speech slice and its verification status.

## Contributing

- Branch from `dev` for features; open pull requests into `dev`.
- No model weights, databases or PDFs in Git. Model assets are pinned by URL and SHA-256 and
  provisioned explicitly during setup.

## Quick Start

These steps assume Python 3.12, Node.js 20.19+ (20.x) or 22.12+, pnpm 9, Git, and `uv` are already
installed. The model setup downloads binary assets and therefore needs internet access on a fresh
machine.

1. **Clone the branch:**

   ```bash
   git clone https://github.com/navgurukul/AI_tutor_offline.git
   cd AI_tutor_offline
   git checkout OAT_Shyam_OfflineAI
   ```

2. **Install prerequisites:** Follow the macOS or Windows instructions above. Install `uv` using
   the matching OS command.

3. **Set up backend and model:** In the first terminal:

   ```bash
   cd backend
   uv sync --python 3.12 --group dev
   uv run python -m ai_tutor.tools.fetch_stt_model
   uv run python -m ai_tutor.tools.check_environment
   ```

4. **Start backend:** In that terminal, activate the environment and run the server:

   **macOS:**

   ```bash
   source .venv/bin/activate
   uvicorn --app-dir src ai_tutor.api.main:create_app --factory --reload
   ```

   **Windows PowerShell:**

   ```powershell
   .\.venv\Scripts\Activate.ps1
   uvicorn --app-dir src ai_tutor.api.main:create_app --factory --reload
   ```

5. **Install frontend:** Open a second terminal at the repository root:

   ```bash
   cd frontend
   pnpm install
   ```

6. **Start frontend:**

   **macOS Borderless Chrome:**

   ```bash
   pnpm dev:borderless
   ```

   **Windows or macOS fallback:**

   ```bash
   pnpm dev
   ```

7. **Open and test:** If the launcher did not open the page, browse to
   `http://127.0.0.1:5173`. Allow microphone access and press Speak; the transcript should appear
   in the composer. Keep both server terminals running.
