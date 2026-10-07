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

## Documentation

Start with the [architecture pack](docs/architecture/AI%20Tutor%20Architecture.md), in particular
**07 · Project structure** for the layout and dependency rules.

## Contributing

- Branch from `dev` for features; open pull requests into `dev`.
- No model weights, databases or PDFs in git. They are pinned by URL and SHA-256 and fetched by tasks.
