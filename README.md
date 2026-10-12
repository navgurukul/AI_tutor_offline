# Offline AI Tutor

A voice-first AI tutor for CBSE students that runs entirely on a Windows laptop, with no internet
connection. Students ask questions by voice or text and get answers grounded in their textbooks,
using a local LLM (Ollama), on-device retrieval (SQLite + sqlite-vec) and on-device speech
(sherpa-onnx STT, Piper TTS).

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

The conversation routes (sessions, turns and speech) are in place with hardcoded responses from
`backend/src/ai_tutor/api/stubs.py`, so the UI can be built against the v1 contract. Each stub is
replaced when its real service lands.

```bash
cd backend
uv sync
uv run uvicorn ai_tutor.api.main:create_app --factory --reload   # http://localhost:8000/docs
uv run pytest
```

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

`uv run pytest` includes real local-model loading, wheel-based PDF extraction and an end-to-end
offline API test. These tests require the bundled model snapshot; missing assets fail explicitly.

### Frontend today

The app opens on the Tutor Conversation screen and works by text: ask a question and watch the
answer stream in with the textbook pages it came from. Every conversation is Class 10 Science for
now; choosing a class and subject, and voice, come later. With the backend running on port 8000:

```bash
cd frontend
pnpm install
pnpm dev          # http://127.0.0.1:5173, with /api proxied to the backend
pnpm test         # unit tests (Vitest)
pnpm e2e          # end-to-end in Chrome (Playwright); starts both servers itself
```

If port 5173 is taken, use another one for both: `pnpm dev --port 5174` and
`UI_PORT=5174 pnpm e2e`.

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

## Documentation

Start with the [architecture pack](docs/architecture/AI%20Tutor%20Architecture.md), in particular
**07 · Project structure** for the layout and dependency rules.

## Contributing

- Branch from `dev` for features; open pull requests into `dev`.
- No model weights, databases or PDFs in git. They are pinned by URL and SHA-256 and fetched by tasks.
