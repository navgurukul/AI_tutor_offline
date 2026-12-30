# AI Tutor Architecture

**Version 0.1, initial draft for team review · 6 Oct 2026**

The architecture of the production offline AI Tutor in one file: the overview and reading guide, documents 01–15, the decision records, the changelog and the API contract. The pack was written as separate documents (`README.md`, `01`–`14`, `adr/`, `openapi.yaml`, `CHANGELOG.md`); this file combines them for review in one place.

## Contents

- [Start here: about this pack](#start-here-about-this-pack)
- [01 · Solution overview](#01--solution-overview)
- [02 · Backend design (tutor-api)](#02--backend-design-tutor-api)
- [03 · API design](#03--api-design)
- [04 · Speech pipeline](#04--speech-pipeline)
- [05 · RAG and ingestion](#05--rag-and-ingestion)
- [06 · Data model](#06--data-model)
- [07 · Project structure](#07--project-structure)
- [08 · Deployment and operations](#08--deployment-and-operations)
- [09 · Security and privacy](#09--security-and-privacy)
- [10 · Quality and testing](#10--quality-and-testing)
- [11 · Delivery plan](#11--delivery-plan)
- [12 · Launcher and process supervisor](#12--launcher-and-process-supervisor)
- [13 · textbook-ingest library](#13--textbook-ingest-library)
- [14 · Modularity: ports, providers and profiles](#14--modularity-ports-providers-and-profiles)
- [15 · Logging and measurement](#15--logging-and-measurement)
- [Decision records (ADRs)](#decision-records-adrs)
  - [ADR-0001 · Borderless Chrome/Edge window, not Electron](#adr-0001--borderless-chromeedge-window-not-electron)
  - [ADR-0002 · Speech runs in the backend: sherpa-onnx STT, Piper TTS](#adr-0002--speech-runs-in-the-backend-sherpa-onnx-stt-piper-tts)
  - [ADR-0003 · Ollama is the model runtime; every model is pinned per release](#adr-0003--ollama-is-the-model-runtime-every-model-is-pinned-per-release)
  - [ADR-0004 · SQLite + sqlite-vec, flat search partitioned by grade](#adr-0004--sqlite--sqlite-vec-flat-search-partitioned-by-grade)
  - [ADR-0005 · Curated and student books live in separate databases](#adr-0005--curated-and-student-books-live-in-separate-databases)
  - [ADR-0006 · The UI orchestrates a turn over REST, SSE and one WebSocket](#adr-0006--the-ui-orchestrates-a-turn-over-rest-sse-and-one-websocket)
  - [ADR-0007 · One backend process; PDF parsing runs in a worker process](#adr-0007--one-backend-process-pdf-parsing-runs-in-a-worker-process)
  - [ADR-0008 · Versioned API with problem+json errors](#adr-0008--versioned-api-with-problemjson-errors)
  - [ADR-0009 · A native launcher and supervisor replaces launch.ps1](#adr-0009--a-native-launcher-and-supervisor-replaces-launchps1)
  - [ADR-0010 · Engines are providers behind ports, chosen by a profile](#adr-0010--engines-are-providers-behind-ports-chosen-by-a-profile)
  - [ADR-0011 · A new repository: backend and frontend at the root, the backend split by component](#adr-0011--a-new-repository-backend-and-frontend-at-the-root-the-backend-split-by-component)
  - [ADR-0012 · Chrome's on-device recognizer first, Sherpa as the fallback](#adr-0012--chromes-on-device-recognizer-first-sherpa-as-the-fallback)
  - [ADR-0013 · An optional online model: DeepSeek through a Supabase gateway, Ollama as the fallback](#adr-0013--an-optional-online-model-deepseek-through-a-supabase-gateway-ollama-as-the-fallback)
- [Architecture pack changelog](#architecture-pack-changelog)
- [API contract (openapi.yaml)](#api-contract-openapiyaml)

## Start here: about this pack

**Version:** 0.1, initial draft for team review · **Date:** 6 Oct 2026 · **Owner:** AI architecture

This pack is the starting point the team reviews, corrects and builds the production AI Tutor
from. It is written for the **new production repository**. The POC repository stays as the
reference implementation and the record of the measurements cited here. The pack starts from the
POC and from the decisions taken on 5–6 Oct 2026:

- the tutor runs in a **borderless Chrome or Edge window** (not Electron),
- a **Python FastAPI backend** does all the work and is the only thing the window talks to,
- **Ollama** hosts the language model and the embedding model, fully offline,
- **Sherpa (sherpa-onnx)** turns the student's speech into text, and **Piper** reads answers
  aloud in an **Indian English voice**,
- answers are grounded in **CBSE Class 8–12 textbooks**, and students can **add their own
  textbook PDFs**. The **`textbook-ingest` library** (`backend/libs/textbook-ingest`) turns every PDF
  into clean text,
- a signed native launcher, **`AITutor.exe`**, starts and supervises everything, replacing the
  POC's PowerShell script (proposed),
- the repository has **`backend/` and `frontend/` at the root**, and the backend is **split by
  component** (tutor, RAG, ingestion, LLM, speech, storage). Every engine (LLM runtime, embeddings,
  vector index, PDF parser, speech) is a provider inside its component, behind a port, and a profile
  picks them. Swapping the LLM engine, or all or part of RAG, is a new folder in that component and
  a configuration change (proposed).

**This is a draft.** Every document is expected to change as the team reviews it. Section
[Working on this pack](#working-on-this-pack) says how.

### Reading order

| # | Document | Read it to learn | Who must read it |
|---|---|---|---|
| 01 | [Solution overview](#01--solution-overview) | Scope, constraints, latency and memory budgets, the big picture | Everyone |
| 02 | [Backend design](#02--backend-design-tutor-api) | Layers, components, the turn pipeline, concurrency, config, errors | Backend |
| 03 | [API design](#03--api-design) and [openapi.yaml](#api-contract-openapiyaml) | Every endpoint, stream, event and error code | Backend, frontend |
| 04 | [Speech pipeline](#04--speech-pipeline) | Microphone to text, answer to voice, the UI turn states | Backend, frontend, speech |
| 05 | [RAG and ingestion](#05--rag-and-ingestion) | Retrieval, the ingestion pipeline, the CBSE corpus build | Backend, content |
| 06 | [Data model](#06--data-model) | Databases, tables, migrations, retention | Backend |
| 07 | [Project structure](#07--project-structure) | The new repository's layout (backend and frontend at the root), the backend's components, dependency rules, tooling, and where the POC's code goes | Everyone |
| 08 | [Deployment and operations](#08--deployment-and-operations) | Install layout, processes, startup, updates, logs | Packaging, support |
| 09 | [Security and privacy](#09--security-and-privacy) | Threats, controls, student data, licences | Everyone |
| 10 | [Quality and testing](#10--quality-and-testing) | Tests, evaluations, CI pipeline, release gates | Everyone |
| 11 | [Delivery plan](#11--delivery-plan) | Milestones, open decisions, risks, POC gaps to fix | Leads, manager |
| 12 | [Launcher and process supervisor](#12--launcher-and-process-supervisor) | Why `launch.ps1` is replaced, and how `AITutor.exe` starts, supervises, updates and stops the stack. Read with 08. | Packaging, backend |
| 13 | [textbook-ingest library](#13--textbook-ingest-library) | The library that cleans and chunks PDFs: stages, API, options, errors, CLI, gaps. Read with 05. | Backend, content |
| 14 | [Modularity: ports, providers and profiles](#14--modularity-ports-providers-and-profiles) | How the LLM engine, the model and every part of RAG are swapped with minimal effort: ports, providers, profiles, conformance kits, swap playbooks. Read with 07. | Everyone |
| 15 | [Logging and measurement](#15--logging-and-measurement) | What is logged and measured: the event log, the turn record and its CSV columns, how evaluation numbers are computed, and how to investigate a slow or failed turn. Read with 02 and 10. | Backend, frontend, QA |
| ADR | [Decision records](#decision-records-adrs) | Why each major choice was made, and what was rejected | Everyone |

### Decision records

| ADR | Decision | Status |
|---|---|---|
| [0001](#adr-0001--borderless-chromeedge-window-not-electron) | Run the UI in a borderless Chrome/Edge window, not Electron | Accepted (team, 6 Oct) |
| [0002](#adr-0002--speech-runs-in-the-backend-sherpa-onnx-stt-piper-tts) | Run speech in the backend: sherpa-onnx for STT, Piper (via sherpa-onnx) for TTS | Accepted (team, 6 Oct) |
| [0003](#adr-0003--ollama-is-the-model-runtime-every-model-is-pinned-per-release) | Ollama is the model runtime; every model is pinned per release | Proposed |
| [0004](#adr-0004--sqlite--sqlite-vec-flat-search-partitioned-by-grade) | SQLite + sqlite-vec with flat search, partitioned by grade | Proposed |
| [0005](#adr-0005--curated-and-student-books-live-in-separate-databases) | Curated and student books live in separate databases | Proposed |
| [0006](#adr-0006--the-ui-orchestrates-a-turn-over-rest-sse-and-one-websocket) | The UI orchestrates a turn over REST, SSE and one WebSocket | Proposed |
| [0007](#adr-0007--one-backend-process-pdf-parsing-runs-in-a-worker-process) | One backend process; PDF parsing runs in a worker process | Proposed |
| [0008](#adr-0008--versioned-api-with-problemjson-errors) | Versioned API (`/api/v1`) with `application/problem+json` errors | Proposed |
| [0009](#adr-0009--a-native-launcher-and-supervisor-replaces-launchps1) | A native, signed launcher and supervisor (`AITutor.exe`, Go) replaces `launch.ps1` | Proposed |
| [0010](#adr-0010--engines-are-providers-behind-ports-chosen-by-a-profile) | Engines are providers behind ports, chosen by a profile | Proposed |
| [0011](#adr-0011--a-new-repository-backend-and-frontend-at-the-root-the-backend-split-by-component) | A new repository: `backend/` and `frontend/` at the root, the backend split by component | Proposed |
| [0012](#adr-0012--chromes-on-device-recognizer-first-sherpa-as-the-fallback) | Dictate with Chrome's on-device recognizer when its language pack is ready, with Sherpa (Canary) otherwise | Accepted |

### Working on this pack

#### Status and versions

- Every document starts with a status line: **Draft**, **In review** or **Reviewed**, with an
  owner and the date it was last reviewed.
- The pack is versioned as a whole in [CHANGELOG.md](#architecture-pack-changelog). It stays at **0.x** while any
  document is a draft. It becomes **1.0** when every document is Reviewed and the Proposed ADRs are
  accepted, rejected or replaced.
- A pull request that changes a document adds a line to the changelog under "Unreleased". The
  owner of the pack cuts a version (0.2, 0.3, …) after each review round.

#### Owners

| Documents | Owner (role) |
|---|---|
| README, 01, 07, 14, ADRs | Architecture |
| 02, 06 | Backend lead |
| 03 and `openapi.yaml` | Backend and frontend leads together |
| 04 | Speech/ML |
| 05, 13 | Content and ingestion, with backend |
| 08, 12 | Packaging |
| 09 | Architecture, with legal for §4.3 and §5 |
| 10 | QA lead |
| 11 | Engineering manager |
| 15 | Backend lead, with the QA lead for §6 |

Replace roles with names once the team is staffed.

#### How to change something

1. Open a pull request against `main` that edits the document, with the label `architecture`.
2. Change the document **in the same pull request as the code** whenever the change comes from
   implementation: an endpoint, a setting, an error code, a table, a folder.
3. Get a review from the document's owner and one person from the stream it affects.
4. Update the status line (Draft → In review → Reviewed) and the "Last reviewed" date when the
   review is done.

#### Rules for decision records

- An ADR's decision is never rewritten after it is **Accepted**. To change course, add a new ADR
  that **supersedes** it and set the old one's status to "Superseded by ADR-00NN".
- A **Proposed** ADR may be edited freely during review, then accepted or rejected with a date.
- New ADRs take the next number and use the same headings: Context, Decision, Consequences,
  Alternatives considered.

#### Review checklist

- Does every number say whether it is measured (with its source) or an estimate?
- Does the document still match the code on `main`?
- Are the cross-references (such as "02 §6") still pointing at the right section?
- Do the diagrams still render? (`npx @mermaid-js/mermaid-cli` or the GitHub preview)
- Has the change been reflected in `openapi.yaml`, the settings table (02 §8) and the error codes
  (03 §5) where it touches them?

### Conventions in this pack

- **Diagrams are Mermaid.** They render in GitHub, VS Code and Notion, and they change in the
  same pull request as the code they describe.
- **Must / should / may** carry their usual meaning: must is a requirement, should is the
  default unless there is a written reason, may is optional.
- **Measured** numbers come from POC runs on the reference laptop and name their source.
  **Estimate** marks a number that milestone M0 must measure before anyone relies on it.
- **POC references.** Paths such as `apps/backend/app/…`, `libs/…`, `packaging/…`,
  `docs/experiments/…` and `docs/groundedness/…` point into the POC repository, branch
  `latency-check` at commit `c3e47e9`, unless another branch is named (for example
  `aibharat-stt`). Paths such as `backend/…`, `frontend/…` and `launcher/…` are in the new
  repository (07). Module paths such as `ai_tutor/rag/…` are under `backend/src/`.
- **Reference laptop:** HP with Intel i5-1145G7 (4 cores, 8 threads, AVX-512), 8 GB RAM
  (7.7 GiB visible), integrated graphics, Windows. Every latency and memory figure in this pack
  is for this machine unless it says otherwise.

### Glossary

| Term | Meaning |
|---|---|
| Turn | One student question and the tutor's answer to it |
| TTFT | Time to first token: from the backend receiving a question to the first word of the answer |
| First audio | From the question being sent to the first sound of the spoken answer. For a spoken question the student also waits `stt_final_ms` before it (15 §6.1). |
| Curated library | The CBSE textbooks the content team builds and ships with each release |
| Student library | Textbooks a student adds on their own laptop |
| Chunk | A passage of a textbook (about 700 characters) that retrieval can return |
| Grounded answer | An answer whose claims are supported by the textbook passages it was given |
| Payload layers | runtime (Python, Ollama, model weights), app (backend and UI code), content (curated library) |
| Launcher | `AITutor.exe`: starts, supervises, updates and stops the stack, and shows the tray icon |
| Test build | A Windows installer for internal testing, built from a tag `installer-*`, with the interim Python launcher in place of `AITutor.exe`. Comes as **full** (its own Ollama, chat model and E5) or **lite** (reuses the ones already on the laptop). See 08 §9. |
| textbook-ingest | The library in `backend/libs/textbook-ingest` (POC: `libs/textbook-ingest`) that turns a textbook PDF into clean, chunked text |
| Component | A major part of the backend with its own folder: tutor, rag, ingestion, llm, speech or storage. It owns its ports, workflow, providers and tests (07). |
| Port | A Python `Protocol` in a component's `ports.py` for one capability, such as `ChatModel` or `VectorIndex` |
| Provider | A folder in a component's `providers/` that implements its ports for one engine, such as `llm/providers/ollama` |
| Profile | A TOML file that picks the provider for every port and sets its values |
| Conformance kit | The test suite every provider of a port must pass |

## 01 · Solution overview

> **Status:** Draft v0.1 · **Owner:** Architecture · **Last reviewed:** not yet

### 1. Purpose

A CBSE student in Class 8–12 asks a question about their textbook, by voice or by typing.
The tutor finds the relevant passages in the textbook and explains the answer in plain
language, on screen and aloud in an Indian English voice. Everything runs on the student's
school laptop with no internet connection. When the laptop does have internet, a better model,
DeepSeek, writes the answers through NavGurukul's gateway; without it, the laptop's own model
does, with no step from the student (ADR-0013).

### 2. Scope of version 1

| In scope | Out of scope for v1 |
|---|---|
| English questions and answers | Hindi and other Indian languages (the design keeps the door open: see 04 §9) |
| Voice input (Sherpa STT) and voice output (Piper, Indian English voice) | Voice cloning, choice of many voices |
| Answers grounded in CBSE Class 8–12 textbooks shipped with the app | Answers from general knowledge when the textbook has nothing |
| Students adding their own textbook PDFs | Scanned (image-only) PDFs, OCR |
| Grade and subject selection, conversation with follow-up questions | Accounts, logins, teacher dashboards |
| Offline install and offline updates (USB or LAN share) | Cloud sync, remote monitoring |
| Windows 10/11 laptops, CPU only | GPUs, macOS, Linux, Android, ChromeOS |

The POC also has quiz and explain endpoints (`/api/tutor/*`). They are parked: kept in the
code but not part of the v1 API.

### 3. Constraints

| Constraint | Consequence for the design |
|---|---|
| **No internet at runtime**; at install, often only a slow, shared connection | The installer carries the program and the textbook library. The models (about 2.5 GB) download once, on the first start, from their pinned sources: resumable, and checked against pinned SHA-256s (08 §9.7). After that nothing goes over the network: no CDN at runtime, no telemetry upload. A laptop that never has internet gets the models folder copied in. *Changed 27 Oct 2026: every model used to ship inside the installer.* Internet, when it happens to be there, is used only for optional online answers (ADR-0013): nothing depends on it. *Changed 16 Nov 2026.* |
| **8 GB laptops with ~1.4–2.9 GiB actually free** (measured: 2.9 GiB free when Ollama starts, 18 Sep; 1.4 GiB free when the chat model loaded in the qwen3.5 run, `docs/experiments/EXP-qwen35-target-run.md`) | Memory is the tightest budget in the system (§5). Every resident model must be accounted for. |
| **4 CPU cores shared by everything** | The language model is CPU-bound. Speech, retrieval and ingestion must not compete with it during a turn (02 §6). |
| **School IT has admin rights only at install time** | Updates must apply without admin: executables in Program Files, everything mutable in ProgramData (08). Test builds install per user and need no admin at all (08 §9). |
| **AppLocker and antivirus on school machines** | No executables launched from ProgramData; vendored Python instead of PyInstaller. The per-user test build runs from `%LOCALAPPDATA%\Programs`, which default AppLocker rules block (08 §9.10). |
| **Shared laptops** | A student's history and books can be seen by the next student unless we design for it (09 §4). |

### 4. System context

```mermaid
flowchart LR
  student(["Student, Class 8–12"])
  it(["School IT or teacher"])
  content(["Content team"])

  subgraph laptop["School laptop · Windows · offline"]
    tutor["AI Tutor"]
  end

  student -- "asks by voice or text,<br/>adds textbook PDFs" --> tutor
  tutor -- "answers on screen<br/>and aloud" --> student
  it -- "installs and updates<br/>from USB or LAN share" --> tutor
  content -- "builds the CBSE corpus,<br/>publishes releases" --> releases[["Release packages<br/>runtime · app · content"]]
  releases -. "carried to schools" .-> it
```

### 5. Quality targets

#### 5.1 Latency (reference laptop)

These targets are what the student feels. Each maps to a field the POC already logs
(`turns-backend.csv`, `turns-frontend.csv`), so they can be checked on every release.

| Metric | Definition | Target p50 | Target p90 | Baseline (measured) |
|---|---|---|---|---|
| `stt_final_ms` | Student stops speaking → final transcript | ≤ 1.5 s | ≤ 2.0 s | New in v1 (includes ~0.7 s of silence that marks the end of speech) |
| `ttft_ms` | Backend receives question → first answer token | ≤ 4.5 s | ≤ 6.5 s | 4.46 s mean, 14 questions, 5 Oct |
| `first_audio_ms` | Question sent → first sound of the answer | ≤ 6.0 s | ≤ 8.0 s | 4.11 s median on 18 Sep with qwen2.5:1.5b and the OS voice. Expect it to rise with Piper |
| `full_reply_ms` | Question sent → last token on screen | ≤ 15 s | ≤ 20 s | 14.4 s mean for a ~670-character answer, 5 Oct |

Two measured facts drive most latency decisions:

- **The answer is written at about 15 ms per character** (measured on 5 Oct, both apps). A
  650-character answer takes about 10 s to write after the first word. Answer length is a
  latency setting (`max_tokens`, the prompt's length guidance).
- **The wait for the first word is mostly the model reading its prompt.** Retrieval is about
  60–75 ms of it, and vector search itself about 2 ms. Every extra character of excerpt in
  the prompt costs time before the first word.

#### 5.2 Memory (reference laptop)

| Component | Resident memory | Source |
|---|---|---|
| Chat model, qwen3.5:2b-q4_K_M (current default) | ~2.2 GiB: 1,175 MiB text weights + up to 958 MiB vision tower + ~120 MiB caches and buffers | Measured, EXP-qwen35-target-run §3 |
| Chat model, qwen2.5:1.5b q4_K_M (alternative) | ~1.0 GiB | Estimate |
| Embedding model, nomic-embed-text | 0.35 GiB | POC `packaging/pins.json` note |
| STT: Whisper base.en int8 + Silero VAD | ~0.2 GiB | Estimate |
| TTS: Piper Indian English voice (63.5 MB file) | ~0.15 GiB | Estimate |
| tutor-api Python process | ~0.2 GiB | Estimate |
| App window (Chrome or Edge renderer) | ~0.3 GiB | Estimate |
| **Total with qwen3.5:2b** | **~3.4 GiB** | Over the 2.9 GiB free |
| **Total with qwen2.5:1.5b** | **~2.2 GiB** | Fits, with ~0.7 GiB headroom |

**As specified, the stack does not fit with the current default model.** Decision D-1 in the
delivery plan settles the model. Milestone M0 measures the real peak working set of the whole
stack on the reference laptop before feature work starts, and the release gate in 10 §6 keeps it
within budget. Options if it still does not fit: a text-only qwen3.5 build without the vision
tower, loading speech models on first use, or a shorter keep-alive for the embedding model.

#### 5.3 Other qualities

| Quality | Requirement |
|---|---|
| Offline | Everything works with no network. The one network call at runtime is the optional online model (ADR-0013): it is tried only when the laptop is registered, and any failure falls back to Ollama on the same question. Tests block all non-loopback sockets and use fake models (10 §3). |
| Groundedness | Release gate on the CBSE gold set: no regression from the last release, zero contradictions (10 §6). |
| Graceful degradation | No library → the tutor says it cannot find the answer. No speech models → text only. A slow or missing model → a clear status message, never a blank screen. |
| Updatability | A code-only update is ~156 KB packed (measured) and applies without admin rights. |
| Privacy | History is local and can be cleared (09). The one exception: with internet, the question, its textbook passages and the last few turns go to DeepSeek through the gateway (09 §4.1, D-10). |
| Accessibility | Every spoken answer is also on screen. Large tap targets, keyboard operable, readable at 1280×800. |

### 6. Containers

```mermaid
flowchart TB
  subgraph device["School laptop"]
    launcher["AITutor.exe<br/>launcher · supervisor · tray"]

    subgraph window["Chrome or Edge · --app window"]
      ui["Tutor UI<br/>React SPA"]
    end

    subgraph api["tutor-api · Python 3.12 · FastAPI · 127.0.0.1:8756"]
      routes["API v1<br/>REST · SSE · WebSocket"]
      services["Components<br/>tutor · rag · ingestion · llm · speech · storage"]
      sherpa["sherpa-onnx, in process<br/>VAD · STT · Piper TTS"]
      worker["Ingest worker process<br/>textbook-ingest"]
    end

    ollama["Ollama · 127.0.0.1:11435<br/>chat model + embedding model"]

    subgraph data["ProgramData"]
      lib[("library.db<br/>curated CBSE corpus")]
      ulib[("user-library.db<br/>student books")]
      state[("state.db<br/>sessions · turns · jobs")]
      logs[["logs<br/>backend · ollama · turn CSVs"]]
    end
  end

  launcher -- starts --> ollama
  launcher -- starts --> api
  launcher -- opens --> window
  ui -- "HTTP, SSE, WebSocket<br/>loopback only" --> routes
  routes --> services
  services --> sherpa
  services -- "/api/chat, /api/embed" --> ollama
  services --> lib
  services --> ulib
  services --> state
  services -- "PDF in, chunks out" --> worker
  services --> logs
```

| Container | Technology | Responsibility |
|---|---|---|
| Launcher | `AITutor.exe`, a signed Go program ([12](#12--launcher-and-process-supervisor)) | Single instance, applies updates, starts and supervises Ollama and the backend inside a Job Object, opens the window, tray icon, graceful and idle shutdown |
| Tutor UI | React 19, Vite, TypeScript | Screens, microphone capture, playback, turn state machine. No business logic. |
| tutor-api | Python 3.12, FastAPI, uvicorn (1 worker) | Every rule of the product: retrieval, prompts, speech, ingestion, persistence. Built from its components (tutor, rag, ingestion, llm, speech, storage) and the providers the profile names ([07](#07--project-structure), [14](#14--modularity-ports-providers-and-profiles)). |
| Ingest worker | Python child process | Parses untrusted PDFs with the `textbook-ingest` library ([13](#13--textbook-ingest-library)), isolated from the API process |
| Ollama | Vendored Ollama, CPU runners only | Runs the chat model and the embedding model |
| library.db | SQLite + sqlite-vec | Curated corpus. Read-only on the laptop, replaced by content updates |
| user-library.db | SQLite + sqlite-vec | Books the student added. Survives content updates |
| state.db | SQLite | Sessions, turns, ingestion jobs |

> **Test builds today** (08 §9) differ from this picture: an interim Python launcher stands in
> for `AITutor.exe`, E5 runs inside tutor-api rather than in Ollama, there is no curated
> `library.db` yet (the NCERT library ships as `user-library.db`), and profiles and chats are in
> `tutor.db`.

### 7. One voice turn, in brief

1. The student taps the mic. The UI streams 16 kHz audio to the backend over a WebSocket.
2. The backend's voice activity detector hears the student stop. Sherpa transcribes the
   utterance and sends the final text back.
3. The UI posts the text as a new turn. The backend embeds the question, searches the
   student's grade and subject in both libraries, and builds a prompt with the best excerpts.
4. Ollama streams the answer. The backend relays it to the UI as server-sent events.
5. The UI shows the words as they arrive. As each sentence completes, it asks the backend
   to synthesize it with Piper and plays the clips back to back.

The full sequence, with timings and failure handling, is in [04 Speech pipeline](#04--speech-pipeline).

### 8. Key decisions

See the [decision records](#decision-records-adrs). In one line each:

1. Borderless Chrome/Edge window instead of Electron (ADR-0001).
2. Speech runs in the backend on sherpa-onnx: STT, VAD and Piper TTS (ADR-0002).
3. Ollama runs every model, and each release pins exact model versions (ADR-0003).
4. SQLite + sqlite-vec with flat search partitioned by grade (ADR-0004).
5. Curated and student books in separate databases (ADR-0005).
6. The UI orchestrates the turn over REST, SSE and one WebSocket (ADR-0006).
7. One backend process; PDF parsing in a worker process (ADR-0007).
8. Versioned API with problem+json errors (ADR-0008).
9. A signed native launcher, `AITutor.exe`, replaces the PowerShell script (ADR-0009, proposed).
10. Engines are providers behind ports, chosen by a profile (ADR-0010, proposed).
11. A new repository with backend and frontend at the root, the backend split by component (ADR-0011, proposed).

### 9. What changes from the POC

| Area | POC today | Production v1 |
|---|---|---|
| Speech in | Chrome's on-device recognizer (needs Chrome 138+ and its language pack) | Chrome's on-device recognizer when its language pack is ready, which the app installs itself; otherwise Sherpa STT in the backend over a WebSocket (ADR-0012). Any Chromium browser works. |
| Speech out | Piper running in the browser (onnxruntime-web, `react-sts-hooks`) | Piper in the backend via sherpa-onnx. The browser only plays WAV clips. |
| Library | One `library.db` for everything | Curated and student libraries split. Content updates cannot delete a student's books. |
| Sessions and jobs | In memory, lost on restart | Persisted in `state.db` |
| API | Unversioned, `{detail, hint}` errors | `/api/v1`, problem+json errors with stable codes, OpenAPI contract in CI |
| Ingestion | Thread in the API process | Worker process, persisted job queue, pauses during a turn |
| Concurrency | Two turns can run at once | One turn at a time per laptop, ingestion yields to it |
| Corpus | 7 NCERT books, built by scripts | CBSE Class 8–12 catalog, a corpus build pipeline with quality and evaluation gates |
| Launcher | PowerShell script in a minimized console, run with `-ExecutionPolicy Bypass`; nothing supervises the processes | `AITutor.exe`: tray icon, Job Object, restarts, signed updates with rollback, no PowerShell at runtime ([12](#12--launcher-and-process-supervisor)) |
| Code organisation | One backend package mixing HTTP, product rules and engine code | A new repository with `backend/` and `frontend/` at the root. The backend is split by component (tutor, rag, ingestion, llm, speech, storage), each with its own providers, and a profile picks them ([07](#07--project-structure), [14](#14--modularity-ports-providers-and-profiles)) |
| PDF cleaning | `textbook-ingest` library, run in a thread of the API process | Same library ([13](#13--textbook-ingest-library)), in a worker process, with identical options on the laptop and the build machine |

## 02 · Backend design (tutor-api)

> **Status:** Draft v0.1 · **Owner:** Backend lead · **Last reviewed:** not yet

### 1. Responsibilities

tutor-api is the whole product except the screen. It:

- serves the UI's static files and the API on `127.0.0.1` only,
- turns speech into text and text into speech (sherpa-onnx, in process),
- retrieves textbook passages and builds the prompt,
- streams answers from the chat model to the UI,
- ingests student textbooks,
- persists sessions, turns and ingestion jobs,
- writes the logs and timing CSVs that releases are measured with.

Its code lives in `backend/` and is organised by **component** (07, 14):

- **tutor** runs the turn,
- **rag** retrieves passages,
- **ingestion** adds books,
- **llm** talks to the chat and embedding models,
- **speech** does STT and TTS,
- **storage** keeps sessions, turns and jobs.

Each component owns its ports, its workflow and its **providers**, the engine-specific code
(Ollama, sqlite-vec, sherpa-onnx, textbook-ingest, SQLite). Three more parts sit around them:
**`api`** turns HTTP into calls on the components, **`composition`** wires them from a profile,
and **`common`** holds the few types and errors they share. A profile decides which providers run.

### 2. Components and layers

```mermaid
flowchart TB
  api["api · tutor-api<br/>routes, HTTP models, error mapping,<br/>middleware, SSE and WebSocket"]
  composition["composition<br/>build(), readiness,<br/>index manifest checks"]
  tutor["tutor<br/>turns, sessions, follow-ups,<br/>context building, prompts"]
  ingestion["ingestion<br/>DocumentParser · jobs · worker"]
  rag["rag<br/>KnowledgeBase · VectorIndex ·<br/>composed retrieval"]
  speech["speech<br/>SpeechToText · TextToSpeech ·<br/>speech text"]
  llm["llm<br/>ChatModel · EmbeddingModel"]
  storage["storage<br/>session, turn and job repositories"]
  common["common<br/>shared types, errors, profile loader,<br/>registry, governor · standard library only"]

  api --> composition
  api --> tutor
  api --> ingestion
  api --> speech
  tutor --> rag
  tutor --> llm
  tutor --> storage
  ingestion --> rag
  ingestion --> storage
  rag --> llm
  speech --> common
  llm --> common
  storage --> common
```

Arrows are imports. Every box may also import `common`; only the lowest of those arrows are drawn.
`composition` builds every component and, through the registry in `common`, loads providers by the
names in the profile.

**Inside each component** the shape is the same (07 §2). `ports.py` declares the Protocols the
component owns. The workflow (`service.py`, or `turns.py` and `sessions.py` in tutor) uses only
ports. Each `providers/<engine>/` folder implements those ports for one engine.

**Dependency rule.** Imports go only the way the arrows point. A component uses another only
through its public surface (`from ai_tutor.rag import KnowledgeBase`), never through its modules
or its providers. `common`, and every component's ports and workflow, import only the standard
library; engine libraries appear only inside providers. Providers never import each other. `api`
never imports a provider; the registry loads them by name. CI enforces this with import-linter
(07 §4).

Why it matters: the team will swap models and engines (D-1, D-2), and the POC already tried three
chat models and two speech stacks. With this split, each of these is one new folder and a profile
change, and the rest of the product does not change (14 §9):

- trying llama.cpp instead of Ollama is a folder in `llm/providers/`,
- Moonshine instead of Whisper is a folder in `speech/providers/`,
- a different RAG approach is a folder in `rag/providers/`, or a rewrite inside `rag/`.

### 3. Services, ports and providers

```mermaid
flowchart LR
  subgraph routes["api.routes.v1"]
    r_sys["system"]
    r_ses["sessions"]
    r_turn["turns (SSE)"]
    r_sp["speech (WS + REST)"]
    r_lib["library"]
  end

  subgraph tutor["tutor"]
    s_turn["TurnService"]
    s_ses["SessionService"]
  end

  subgraph ingestion["ingestion"]
    s_ing["IngestionService<br/>+ JobQueue + worker"]
    p_parse["DocumentParser"]
  end

  subgraph speech["speech"]
    s_sp["SpeechService"]
    p_stt["SpeechToText"]
    p_tts["TextToSpeech"]
  end

  subgraph rag["rag"]
    p_kb["KnowledgeBase"]
  end

  subgraph llm["llm"]
    p_chat["ChatModel"]
  end

  subgraph storage["storage"]
    p_repo["Repositories"]
  end

  subgraph shared["composition · common"]
    s_ready["ReadinessService"]
    gov["ResourceGovernor"]
  end

  r_turn --> s_turn
  r_ses --> s_ses
  r_sp --> s_sp
  r_lib --> s_ing
  r_sys --> s_ready
  s_turn --> p_chat
  s_turn --> p_kb
  s_turn --> s_ses
  s_turn --> gov
  s_ses --> p_repo
  s_sp --> p_stt
  s_sp --> p_tts
  s_sp --> gov
  s_ing --> p_parse
  s_ing --> p_kb
  s_ing --> p_repo
  s_ing --> gov
```

Paths are under `backend/src/ai_tutor/`.

| Part | Responsibility | Lives in | Ported from (POC) |
|---|---|---|---|
| TurnService | Runs one turn: retrieve, build the prompt, stream, record timings, persist | `tutor/turns.py` | `routers/chat.py` |
| Context building | Shortens passages, applies the character budget, formats the excerpts | `tutor/passages.py` | `services/rag/retrieval.py` |
| SessionService | Sessions, excerpt reuse | `tutor/sessions.py` | `services/sessions.py`, `rag/followup.py` (not carried over, 05 §2) |
| ComposedKnowledgeBase | The default `KnowledgeBase` provider: query text, embedding, search in both libraries, merge, cut-off | `rag/providers/composed/` | `services/rag/retrieval.py` |
| IngestionService + JobQueue | Upload intake, duplicate check, jobs, worker process, hand-off to `KnowledgeBase` for embedding and indexing | `ingestion/service.py`, `jobs.py`, `worker.py` | `services/rag/ingest.py` |
| SpeechService | STT streams, one-shot transcription, synthesis, voice list, thread pool | `speech/service.py` | `aibharat-stt` branch |
| ReadinessService | Per-component status for `/api/v1/ready` and the system events stream | `composition/readiness.py` | `routers/health.py` |
| ResourceGovernor | One turn at a time; makes ingestion wait while a turn runs; thread budgets | `common/governor.py` | New |
| Ollama provider | `ChatModel` and `EmbeddingModel` over Ollama's HTTP API; runtime service | `llm/providers/ollama/` | `services/ollama_client.py`, `rag/embeddings.py` |
| sqlite-vec provider | `VectorIndex` for the curated and student files | `rag/providers/sqlite_vec/` | `services/rag/store.py` |
| textbook-ingest provider | `DocumentParser`; maps the library's errors (13 §8) | `ingestion/providers/textbook_ingest/` | `services/rag/ingest.py` (the call into the library) |
| sherpa provider | `SpeechToText` (Silero VAD + Whisper) and `TextToSpeech` (Piper voice) | `speech/providers/sherpa/` | `aibharat-stt` branch: `services/stt.py`, `tts.py` |
| SQLite state provider | Session, turn and job repositories | `storage/providers/sqlite/` | New |
| Internal control routes | `/internal/activity` and `/internal/shutdown` for the launcher, behind a per-launch token (12 §7) | `api/routes/internal.py` | New |

### 4. Ports

The ports, their rules, the capabilities they declare and their conformance kits are specified in
[14 §2–§3](#14--modularity-ports-providers-and-profiles). In short: `ChatModel`, `EmbeddingModel`, `KnowledgeBase`,
`VectorIndex` (with optional `LexicalIndex` and `Reranker`), `DocumentParser`, `SpeechToText`,
`TextToSpeech`, and the session, turn and job repositories. Each port lives in the `ports.py` of
the component that owns it (07 §3).

Two runtime rules belong here:

- **Blocking providers run on worker threads.** sherpa-onnx and SQLite calls are synchronous and
  CPU- or disk-bound. Providers that declare `blocking = True` are called on a dedicated thread
  pool (2 threads for speech) so the event loop never stalls.
- **Closing a stream cancels the work.** `ChatModel.stream()` is an async iterator; TurnService
  closes it on cancellation, and every provider must stop generating within a second (checked by
  the kit).

### 5. The turn pipeline

Steps TurnService runs for `POST /api/v1/sessions/{id}/turns`. Values are those of the reference
profile (14 §5), which carry over the POC's measured settings. The timing fields are the columns
already in `turns-backend.csv`.

| # | Step | Detail | Logged as |
|---|---|---|---|
| 1 | Acquire the turn gate | One active turn per laptop. A second request gets `409 TURN_IN_PROGRESS`. | – |
| 2 | Record the question | Append to the session, assign `turn_id`, emit `turn.started` | `turn_id` |
| 3 | Take the question as it is | No follow-up handling yet (D-9): the question alone is the search text, and nothing from earlier turns reaches the prompt. Passages repeated from the last turn keep their exact text (session excerpts). | – |
| 4 | Retrieve | `KnowledgeBase.retrieve()`. The default composition embeds the query (nomic-embed-text with its `search_query:` prefix), searches both libraries in the grade partition with a subject filter, `k` = 2 each, merges by distance and drops anything over `max_distance` = 0.42 | `retrieval_ms`, `sources` |
| 5 | Fit the excerpts | Core context building: each passage ≤ `context.passage_max_chars` (600) around the query; total ≤ `context.budget_chars` (1,000); cut the tail instead of dropping a passage | `context_chars` |
| 6 | Build messages | From the profile's template set (`poc-v1`): `[system: persona, then the excerpts]` + `[user: the question]` (05 §3). Layout pinned by `tutor/tests/test_prompts.py`, which builds every template set. | prompt log (dev only) |
| 7 | Stream | `ChatModel.stream()` with `generation.temperature` 0.3 and `generation.max_tokens` 400. The Ollama provider adds its own options from its section: `num_ctx` 4096, `keep_alive` -1, `think: false`. | `ttft_ms`, `prefill_ms` |
| 8 | Relay | Each token goes out as `answer.delta` immediately. No buffering. | – |
| 9 | Finish | Persist the turn, emit `answer.completed` with the provider's `UsageReport` and the timings, write the CSV row, release the gate | `total_ms`, `answer_chars` |
| 10 | Memory hook | After `finish_turn` in `TurnService.run()`'s `finally` block, enqueue at most one memory job for a completed online turn. The hook is non-blocking and is a no-op for offline, disabled-memory, errored, cancelled, or unprofiled turns. Extraction starts only after the chat stream ends and a quiet period. | `job_id`, status, counts, latency, prompt version |

**Cancellation.** If the UI aborts the stream (student taps stop, or asks again), Starlette
cancels the response task. TurnService then closes the `ChatModel` stream so generation stops and
the CPU is freed, marks the turn `cancelled`, and releases the gate. An integration test covers
this (10 §3).

**No passages found.** The system prompt tells the model to answer only from the Context
section, so it declines. `retrieval.completed` carries `sources: []` so the UI can say "I
couldn't find this in your textbooks". Skipping the model call in this case would save about
4 s and is in the backlog (11 §3), pending a product decision.

### 6. Concurrency and the resource governor

The laptop has 4 cores. The chat model wants all of them for the whole turn. ResourceGovernor
enforces three rules:

1. **One turn at a time.** An `asyncio.Lock` held from step 1 to step 9.
2. **Ingestion yields to the student.** Before each embedding batch, IngestionService calls
   `await governor.idle()`, which waits while a turn or an STT stream is active and for 2 s after
   it ends. The ingest worker process runs at below-normal priority.
3. **Speech gets a fixed thread budget.** `speech_to_text.threads` = 2 and
   `text_to_speech.threads` = 1 in the profile, because synthesis overlaps the model writing the
   next sentence. The chat engine keeps its default thread count (one per physical core).

Uvicorn runs **one worker**. All state (sessions, the gate, loaded speech models) is in one
process. Do not add workers: each would load its own speech models and break the gate.

### 7. Startup and readiness

```mermaid
sequenceDiagram
  autonumber
  participant L as AITutor.exe
  participant O as Ollama
  participant A as tutor-api
  participant W as Window (UI)

  L->>O: start the profile's runtime services in the Job Object
  L->>O: poll /api/version
  L->>A: start python -m ai_tutor.api.serve (env + control token)
  activate A
  A->>A: load the profile, build services from the registry (14 §6)
  A->>A: open state.db and both libraries, run migrations
  A->>A: check index manifests against the profile (14 §8)
  A-->>L: /health = 200 (process is up)
  L->>W: open --app=http://127.0.0.1:8756/
  par warm-up in background
    A->>O: ChatModel.warm(): load the chat model
    A->>O: EmbeddingModel warm-up
    A->>A: load VAD, STT, TTS models
  end
  W->>A: GET /api/v1/system/events (stream stays open)
  A-->>W: readiness.changed (components loading)
  A-->>W: readiness.changed (ready)
  deactivate A
  Note over W: mic and send enabled only when ready
```

`/health` answers as soon as the process serves requests; the launcher only needs that.
`/api/v1/ready` reports each component (`llm`, `embedder`, `stt`, `tts`, `library`) as
`loading`, `ready`, `degraded` or `unavailable`, with a hint. The UI receives the same information
as `readiness.changed` events on `/api/v1/system/events` (03 §3), and the open stream tells the
backend that a window is open (12 §7). The UI enables the controls a component supports as soon as
that component is ready. Text questions work before speech loads.

Cold start numbers to plan around (measured, EXP-qwen35-target-run §4): chat model 6.3 s,
embedding model 2.5 s.

### 8. Configuration

Configuration comes from two places:

1. **The profile** (TOML, 14 §5): which provider runs each port, and every tuning value.
2. **Process settings** from environment variables set by the launcher: where things are, how the
   process binds, and the overrides a site is allowed to make.

Precedence: an allowed environment override, then the profile, then the provider's default.

**Process settings (environment)**

| Variable | Set by | Purpose |
|---|---|---|
| `AITUTOR_PROFILE` | Launcher | Path of the profile to load |
| `AITUTOR_CONTENT_DIR`, `AITUTOR_STATE_DIR`, `AITUTOR_MODELS_DIR`, `AITUTOR_LOG_DIR` | Launcher | Fill the profile's `{content}`, `{state}`, `{models}` placeholders; where logs go. Today only `{models}` and the log directory are read. |
| `AITUTOR_DB_PATH`, `AITUTOR_TUTOR_DB_PATH`, `AITUTOR_EMBEDDING_MODEL_PATH`, `AI_TUTOR_TTS_MODEL_DIR` | Launcher (test builds) | The student library, `tutor.db`, the E5 folder and the TTS voice folder, named directly until the profile's placeholders cover them (08 §9.7) |
| `WEB_DIR` | Launcher | The built UI, served at `/` from the API's origin. Unset in development, where Vite serves the UI. |
| `BIND_HOST`, `BIND_PORT` | Launcher | 127.0.0.1, 8756. Never 0.0.0.0 in a packaged build: `ai_tutor.api.serve` refuses a non-loopback host when `PACKAGED`. |
| `PACKAGED` | Launcher | Turns on the local-only guard, turns off `/docs` and dev routes |
| `AITUTOR_CONTROL_TOKEN` | Launcher, at each start | Required by `/internal/*` (12 §7). Unset in development, which turns those routes off. |
| `AITUTOR_BUILD_ID` | Launcher, from the payload's `config/build.json` | The commit a packaged build was made from, added to `app_version` as `0.1.0+e612ab0` |
| `AITUTOR__<SECTION>__<KEY>` | Launcher, from the site allow-list | Overrides one profile value (14 §5) |
| `AITUTOR_RUN_LABEL` | A developer or the evals tool | Names a measurement run, such as `exp007-k3`, in `app.started` and every turn row (15 §3.5) |

**Where the POC's settings went**

| POC setting | Profile key | Reference value |
|---|---|---|
| `OLLAMA_MODEL`, `NUM_CTX` | `chat_model.model`, `chat_model.num_ctx` | D-1, 4096 |
| `TEMPERATURE`, `MAX_TOKENS` | `generation.temperature`, `generation.max_tokens` | 0.3, 400 |
| `RAG_EMBEDDING_MODEL`, `RAG_EMBEDDING_DIMS` | `embedding_model.model` (the provider reports `dims`) | nomic-embed-text, 768 |
| `RAG_TOP_K`, `RAG_MAX_DISTANCE` | `knowledge_base.k`, `knowledge_base.max_distance` | 2, 0.42 |
| `RAG_PASSAGE_MAX_CHARS`, `RAG_CONTEXT_MAX_CHARS` | `context.passage_max_chars`, `context.budget_chars` | 600, 1,000 |
| `HISTORY_QUESTIONS`, `RAG_CARRY_FOLLOWUPS` | Not carried over: v1 has no follow-up handling yet (D-9) | – |
| `RAG_CHUNK_CHARS`, `RAG_CHUNK_OVERLAP_CHARS`, `RAG_FILTER_CORPUS`, `RAG_EXERCISE_PAGE_RATIO` | `document_parser.*` | 700, 105, true, 0.40 |
| `RAG_DB_PATH` | `knowledge_base.vector_index.curated_path` (and `student_path`, new) | `{content}/current/library.db` |
| `STT_NUM_THREADS` | `speech_to_text.threads` (and `model`, `vad_min_silence_ms`, `max_utterance_s`) | 2 (whisper-base.en-int8, 700, 30) |
| `TTS_NUM_THREADS` | `text_to_speech.threads` (and `voice`, `length_scale`) | 1 (en_IN-indian_accent_60, 1.2) |
| `RAG_MAX_UPLOAD_MB` | `ingestion.max_upload_mb` (and `max_pages`, `timeout_s`) | 80 (600, 900) |
| new | `storage.history_retention_days` | 30 (D-4) |
| new | `speech_to_text.preload`, `text_to_speech.preload` | true; false loads on first use (memory fallback) |
| `FORCE_FOLLOW_UP_PROMPT` | Not carried over. An A/B run uses a second profile. | – |

The launcher's idle shutdown (`IDLE_SHUTDOWN_MINUTES`, 30) is launcher configuration, not backend
configuration (12 §4).

### 9. Errors

Components raise typed exceptions that carry a stable code (`ai_tutor/common/errors.py`).
Providers raise only these errors (14 §2). `ai_tutor/api/errors.py` maps them to
`application/problem+json` (03 §5). Nothing else in the codebase builds error responses.

```python
class TutorError(Exception):
    code: str          # e.g. "BOOK_DUPLICATE"
    status: int        # HTTP status
    detail: str        # sentence a student or teacher can read
    hint: str | None   # what to do about it
```

Rules:

- Every error a student can see has a `detail` written for a student and a `hint` that says
  what to do. The UI shows them as written.
- An unexpected exception becomes `500 INTERNAL` with the request id. The stack trace goes to
  the log, never to the response.
- Errors inside an open stream are sent as an `error` event (the HTTP status is already 200).

### 10. Logging and telemetry

Specified in full in [15 · Logging and measurement](#15--logging-and-measurement). In short:

| Output | Format | Content | Retention |
|---|---|---|---|
| `logs\backend.log` | JSON lines, rotating 10 MB × 5 | Level, logger, message, event name and fields, `request_id`, `session_id`, `turn_id` (15 §3) | Rotation |
| `logs\turns-backend.csv` | CSV, one row per turn, whether it completed, was cancelled or failed | Timings and sizes only: the POC's columns, then `profile`, `chat_model` and the columns in 15 §4.2 | 90 days |
| `logs\turns-frontend.csv` | CSV, one row per turn | What the student felt: `ttft_ms` (painted), `first_sentence_ms`, `first_audio_ms`, `full_reply_ms`, `fully_spoken_ms` (15 §5) | 90 days |
| `logs\prompts.jsonl` | JSON lines | Full prompts and answers. **Development only**: refused when `PACKAGED` | n/a |

The CSVs never contain question or answer text. They are what every latency claim in this
project has been measured from, so their columns are a contract: add columns at the end and
never repurpose one. The timing columns are filled from the provider's `UsageReport`, so they keep
their meaning when the engine changes. Every request gets an `X-Request-ID` (generated if absent),
echoed in the response and attached to every log line.

### 11. Performance rules

These come from POC measurements. Treat breaking one as a design change that needs numbers.

1. **Keep the persona identical byte for byte across a session's turns** and put it first. A
   stable prefix is what lets a cache-reusing model skip re-reading it. Any per-turn text (date,
   name, excerpts) goes after it; in `poc-v1` the excerpts follow the persona in the same system
   message. `tutor/tests/test_prompts.py` pins this.
2. **Excerpt characters cost first-word time.** Do not raise `context.budget_chars` or
   `knowledge_base.k` without a latency measurement on the reference laptop.
3. **Answer length costs whole-reply time** at about 15 ms per character. `generation.max_tokens`
   400 is a cap, not a target.
4. **Never run two model calls at once.** The gate exists because two generations on 4 cores make
   both slow.
5. **Warm everything at startup**, never on the first question. The page-load warm-up from the POC
   (a throwaway chat request) is replaced by backend warm-up plus readiness events.
6. **Measure on the reference laptop, paced like a student.** Back-to-back benchmarks run 21–27 %
   slower because the laptop throttles after about 30 s of load (measured in exp006).

## 03 · API design

> **Status:** Draft v0.1 · **Owner:** Backend and frontend leads · **Last reviewed:** not yet

The machine-readable contract is [openapi.yaml](#api-contract-openapiyaml) (OpenAPI 3.1). This document
explains the conventions, the two streaming protocols OpenAPI cannot fully describe, the
error codes, and how the POC's routes move to v1.

### 1. Conventions

| Topic | Rule |
|---|---|
| Base URL | `http://127.0.0.1:8756` packaged, `http://localhost:8000` in development. Same origin as the UI. |
| Versioning | Everything under `/api/v1`. Additive changes (new fields, new endpoints, new event types) stay in v1. Removing or renaming anything needs `/api/v2`. Clients ignore unknown fields and unknown event types. |
| Exception | `GET /health` stays unversioned at the root, because the launcher polls it. |
| Naming | Plural nouns for collections (`/sessions`, `/books`). JSON fields in `snake_case`. |
| IDs | `session_id`, `turn_id`, `job_id`: 32 lowercase hex characters (uuid4). `book_id`: a stable string key, `cbse-2026-g10-science-p1` for curated books, `s-` plus 12 hex characters of the PDF's SHA-256 for student books. Two databases mean integer ids would collide. |
| Time | RFC 3339 in UTC, for example `2026-10-06T09:14:03Z`. Durations are integers in milliseconds, named `*_ms`. |
| Errors | `application/problem+json` (RFC 9457) with a stable `code` (§5). |
| Request id | Every response carries `X-Request-ID`. The UI may send one, and the backend generates one if it is missing. It is in every log line. |
| Streams | Answers and job progress use Server-Sent Events. Microphone audio uses one WebSocket. |
| Lists | Small by nature in v1 (books ≤ ~100, jobs ≤ 50, sessions ≤ 50), so `limit` only, no cursors. |
| Docs | `/docs` and `/openapi.json` exist in development builds only. |
| Dev-only routes | `/api/v1/dev/*` return 404 when `PACKAGED=true`. |
| Internal routes | `/internal/*` serve only the launcher, need its control token, answer 404 otherwise, and are not part of this contract (`include_in_schema=False`). See 12 §7. |

### 2. Endpoint catalogue

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/health` | Process is up (launcher) | 200 |
| GET | `/api/v1/ready` | Per-component readiness | 200 ready, 503 not yet |
| GET | `/api/v1/system/info` | Versions of app, payload, corpus and models | 200 |
| GET | `/api/v1/system/events` | Readiness changes, pushed. The open stream also tells the backend a window is open. | 200 |
| POST | `/api/v1/sessions` | Start a session with a grade and subject | 201 |
| GET | `/api/v1/sessions` | Recent sessions on this laptop | 200 |
| GET | `/api/v1/sessions/{session_id}` | One session | 200 |
| PATCH | `/api/v1/sessions/{session_id}` | Change grade or subject | 200 |
| DELETE | `/api/v1/sessions/{session_id}` | Delete one session and its turns | 204 |
| DELETE | `/api/v1/sessions` | Clear all history on this laptop | 204 |
| POST | `/api/v1/sessions/{session_id}/turns` | Ask a question. SSE stream by default, JSON with `Accept: application/json` | 200 |
| GET | `/api/v1/sessions/{session_id}/turns` | The session's turns | 200 |
| GET | `/api/v1/sessions/{session_id}/turns/{turn_id}` | One turn | 200 |
| WS | `/api/v1/speech/stt/stream` | Stream microphone audio, receive the transcript (§4) | 101 |
| POST | `/api/v1/speech/stt` | Transcribe one WAV clip (tests, fallback) | 200 |
| POST | `/api/v1/speech/tts` | Synthesize one sentence to WAV | 200 |
| GET | `/api/v1/speech/voices` | Available voices | 200 |
| GET | `/api/v1/library/catalog` | Grades and subjects, for pickers | 200 |
| GET | `/api/v1/library/books` | Books, filter by grade, subject, library | 200 |
| GET | `/api/v1/library/books/{book_id}` | One book | 200 |
| POST | `/api/v1/library/books` | Upload a PDF and start ingestion | 202 |
| DELETE | `/api/v1/library/books/{book_id}` | Remove a student book | 204 |
| GET | `/api/v1/library/jobs` | Ingestion jobs | 200 |
| GET | `/api/v1/library/jobs/{job_id}` | One job | 200 |
| GET | `/api/v1/library/jobs/{job_id}/events` | Job progress as SSE | 200 |
| POST | `/api/v1/library/jobs/{job_id}/cancel` | Cancel a queued or running job | 202 |
| POST | `/api/v1/telemetry/turns` | UI-side timings for a turn | 204 |
| POST | `/api/v1/dev/search` | Search the libraries directly (dev only) | 200 |
| POST | `/api/v1/dev/groundedness/{turn_id}` | Grade a gold-set turn (dev only) | 200 |

### 3. The answer stream (SSE)

`POST /api/v1/sessions/{session_id}/turns` with `Accept: text/event-stream`.

```http
POST /api/v1/sessions/5f0c.../turns HTTP/1.1
Content-Type: application/json
Accept: text/event-stream

{"question": "Why does a compass needle move near a wire carrying current?", "input_mode": "voice"}
```

The UI reads it with `fetch` and a stream reader, because `EventSource` cannot POST. Every
event has an `id` (a sequence number) and JSON `data`:

```text
id: 1
event: turn.started
data: {"turn_id":"9a1e...","session_id":"5f0c...","model":"qwen3.5:2b-q4_K_M","created_at":"2026-10-06T09:14:03Z"}

id: 2
event: retrieval.completed
data: {"sources":[{"book_id":"cbse-2026-g10-science","title":"Science, Class 10","grade":10,"subject":"science","heading":"Magnetic field and field lines","page_start":196,"page_end":197,"library":"curated","distance":0.21}],"context_chars":912,"retrieval_ms":64,"follow_up":false}

id: 3
event: answer.delta
data: {"text":"A wire"}

id: 4
event: answer.delta
data: {"text":" carrying current makes"}

: ping

id: 41
event: answer.completed
data: {"turn_id":"9a1e...","answer":"A wire carrying current makes a magnetic field around it ...","finish_reason":"stop","usage":{"prompt_tokens":402,"completion_tokens":131},"timings":{"retrieval_ms":64,"prefill_ms":3870,"ttft_ms":4120,"total_ms":12950}}
```

| Event | When | Data |
|---|---|---|
| `turn.started` | Immediately | `turn_id`, `session_id`, `model`, `created_at` |
| `retrieval.completed` | Before the first token | `sources[]` (may be empty), `context_chars`, `retrieval_ms`, `follow_up` |
| `answer.delta` | Every token, unbuffered | `text` |
| `answer.completed` | Last event of a successful turn | Full `answer`, `finish_reason` (`stop` or `length`), `usage`, `timings` |
| `error` | Instead of `answer.completed` when something fails mid-stream | A problem object (§5) |

Rules:

- A `: ping` comment every 15 s keeps proxies and the reader alive. Ignore it.
- The stream always ends with exactly one `answer.completed` or one `error`.
- To cancel, abort the fetch. The backend stops generation and records the turn as `cancelled`.
- Errors before the stream starts (unknown session, a turn already running, model down) are
  normal HTTP errors with a problem body, not events.

With `Accept: application/json` the same request returns the finished `Turn` object, which is
useful for tests and scripts.

**Job progress** uses the same format on `GET /api/v1/library/jobs/{job_id}/events`. It is a
GET, so `EventSource` works. The first event is the current snapshot. Events: `job.progress`,
`job.completed`, `job.failed`, `job.cancelled`, each carrying the full `Job` object. The stream
closes after a terminal event.

**System events** use the same format on `GET /api/v1/system/events`. The UI opens this stream
when the window loads and keeps it open. Events: `readiness.changed` (the full `Readiness` object,
sent first on connect and then whenever a component changes state) and `shutdown.pending`
(`reason`: `idle`, `update`, `quit` or `signout`, and `seconds` until the stop). The backend counts
open streams to know whether a window is open, which the launcher's idle shutdown relies on
(12 §7). If the stream drops, the UI reconnects after 2 s.

### 4. The microphone stream (WebSocket)

`ws://127.0.0.1:8756/api/v1/speech/stt/stream` carries one utterance per connection: the
student taps the mic, speaks, and the socket closes after the final transcript.

```mermaid
sequenceDiagram
  participant UI
  participant API as tutor-api
  UI->>API: open WebSocket (Origin checked)
  UI->>API: {"type":"start","sample_rate":16000,"language":"en"}
  API-->>UI: {"type":"ready","model":"whisper-base.en-int8","sample_rate":16000}
  loop every 20–100 ms
    UI->>API: binary PCM16LE mono frame
  end
  API-->>UI: {"type":"speech_started","at_ms":420}
  API-->>UI: {"type":"partial","text":"why does a compass"} (streaming models only)
  Note over API: ~700 ms of silence, or the student taps Send
  UI->>API: {"type":"stop"} (only if the student tapped Send)
  API-->>UI: {"type":"final","text":"Why does a compass needle move near a wire carrying current?","reason":"silence","duration_ms":3120,"decode_ms":340}
  API-->>UI: close 1000
```

| Direction | Message | Meaning |
|---|---|---|
| UI → API | `{"type":"start","sample_rate":16000,"language":"en"}` | Must be the first message. Only 16000 Hz is accepted in v1. |
| UI → API | Binary frames | Little-endian 16-bit mono PCM, 20–100 ms each, at most 64 KB per frame |
| UI → API | `{"type":"stop"}` | Student tapped Send: finish now |
| API → UI | `{"type":"ready", ...}` | Engine is ready, send audio |
| API → UI | `{"type":"speech_started","at_ms":n}` | Voice detected, the UI can show "listening…" |
| API → UI | `{"type":"partial","text":"..."}` | Interim text. Only from streaming models, so the UI must not depend on it. |
| API → UI | `{"type":"final","text":"...","reason":"silence\|stop\|max_length","duration_ms":n,"decode_ms":n}` | The transcript. Empty `text` means nothing intelligible was heard. |
| API → UI | `{"type":"error","code":"...","detail":"..."}` | Followed by a close |

| Limit | Value | Behaviour |
|---|---|---|
| End of speech | 700 ms of silence (`speech_to_text.vad_min_silence_ms`) | `final` with `reason: silence` |
| Longest utterance | 30 s (`speech_to_text.max_utterance_s`) | `final` with `reason: max_length` |
| No audio after `start` | 10 s | `error` `STT_NO_AUDIO`, close |
| Wrong origin | Origin is not the app's own | Close 1008 before `ready` |

Close codes: 1000 normal, 1008 policy (bad origin), 1011 internal error, 4400 bad `start`
message, 4503 STT unavailable.

WebSockets are not covered by CORS, so the backend **must** check the `Origin` header itself
(09 §3).

### 5. Errors

Every error response is `application/problem+json`:

```json
{
  "type": "urn:ai-tutor:error:book-duplicate",
  "title": "Book already in the library",
  "status": 409,
  "code": "BOOK_DUPLICATE",
  "detail": "This PDF is already in your library as \"Science, Class 9\".",
  "hint": "Delete it first if you want to add it again.",
  "request_id": "0b7d3c9e4f1a4e8f9a6c2d1b5e7f3a90"
}
```

`code` is the field clients branch on. `detail` and `hint` are written for a student or teacher
and may be shown as they are.

| Code | HTTP | When |
|---|---|---|
| `VALIDATION_FAILED` | 422 | A field is missing or out of range. `errors[]` lists the fields. |
| `SESSION_NOT_FOUND` | 404 | Unknown or expired session |
| `TURN_NOT_FOUND` | 404 | Unknown turn |
| `TURN_IN_PROGRESS` | 409 | A turn is already running on this laptop |
| `LLM_UNAVAILABLE` | 503 | Ollama is not running or the model is not installed |
| `LLM_LOADING` | 503 | The model is still loading. Retry after `Retry-After` seconds. |
| `LLM_TIMEOUT` | 504 | The model stopped responding mid-answer |
| `LIBRARY_UNAVAILABLE` | 503 | The library database could not be opened |
| `EMBEDDING_MODEL_MISMATCH` | 503 | A library was built with a different embedding model. Needs a rebuild. |
| `BOOK_NOT_FOUND` | 404 | Unknown book |
| `BOOK_READ_ONLY` | 403 | Tried to delete a curated book |
| `BOOK_DUPLICATE` | 409 | The same PDF (same SHA-256) is already in either library |
| `UPLOAD_TOO_LARGE` | 413 | Over `ingestion.max_upload_mb` (80 MB) |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Not a PDF (checked by content, not by file name) |
| `BOOK_UNREADABLE` | job error | Scanned, encrypted, or fonts without a Unicode map. `hint` says which. |
| `BOOK_TOO_LONG` | job error | Over `ingestion.max_pages` (600) |
| `INGEST_TIMEOUT` | job error | The worker exceeded `ingestion.timeout_s` |
| `INGEST_INTERRUPTED` | job error | The app closed while the book was being added. Retry from the stored PDF. |
| `JOB_NOT_FOUND` | 404 | Unknown job |
| `JOB_NOT_CANCELLABLE` | 409 | The job has already finished |
| `STT_UNAVAILABLE` | 503 | Speech recognition model missing or failed to load |
| `STT_NO_AUDIO` | WS error | No audio arrived after `start` |
| `AUDIO_INVALID` | 400 | Not 16 kHz mono 16-bit WAV, or longer than 30 s |
| `TTS_UNAVAILABLE` | 503 | Voice model missing or failed to load |
| `TEXT_TOO_LONG` | 422 | TTS text over 600 characters. Send one sentence at a time. |
| `HOST_REJECTED` | 421 | Host header is not loopback (DNS rebinding guard) |
| `CROSS_SITE_REJECTED` | 403 | A write came from another site (`Sec-Fetch-Site`) |
| `INTERNAL` | 500 | Anything unexpected. Quote the `request_id`. |

### 6. Moving from the POC routes

The new repository starts at v1 and has no compatibility layer: the POC keeps its own routes, and
the UI is ported to v1 in the new repository. This table maps the POC's routes for that port.

| POC route | v1 |
|---|---|
| `GET /health` | `GET /health` (kept) plus `GET /api/v1/ready` |
| `POST /api/chat/stream`, `GET /api/chat/stream` | `POST /api/v1/sessions/{id}/turns` (SSE) |
| `POST /api/chat` | Same, with `Accept: application/json` |
| `/api/sessions`, `/api/sessions/{id}` | `/api/v1/sessions`, `/api/v1/sessions/{id}` |
| `GET /api/library/status` | `GET /api/v1/library/catalog` and the `library` block of `/api/v1/ready` |
| `GET`, `POST /api/library/documents`; `DELETE /api/library/documents/{id}` | `/api/v1/library/books` |
| `GET /api/library/jobs`, `/api/library/jobs/{id}` | `/api/v1/library/jobs`, `/api/v1/library/jobs/{id}`, plus `/events` |
| `POST /api/library/search` | `POST /api/v1/dev/search` (dev builds only) |
| `POST /api/telemetry/turn` | `POST /api/v1/telemetry/turns` |
| `POST /api/groundedness/{turn_id}` | `POST /api/v1/dev/groundedness/{turn_id}` (dev builds only) |
| `POST /api/tutor/explain`, `/quiz`, `/evaluate` | Not in v1 (parked) |
| `POST /api/stt`, `POST /api/tts` (`aibharat-stt` branch) | `WS /api/v1/speech/stt/stream`, `POST /api/v1/speech/stt`, `POST /api/v1/speech/tts` |

Visible changes from the POC: errors now have a `code`. The turn stream's events are renamed
(`start` → `turn.started`, `sources` → `retrieval.completed`, `token` → `answer.delta`,
`done` → `answer.completed`). Library "documents" are now "books" with string ids.

### 7. Keeping the contract honest

- `openapi.yaml` is written first and reviewed like code. FastAPI generates its own schema
  from the Pydantic models. A CI step compares the two and fails on any difference that is not
  in an allow-list (10 §4).
- The UI's TypeScript types are generated from `openapi.yaml` with `openapi-typescript`
  into `frontend/src/api/types.gen.ts`. Nobody edits that file by hand.
- Contract tests send real requests to the app with fake model adapters and validate every
  response, including each SSE event's `data`, against the schemas.

## 04 · Speech pipeline

> **Status:** Draft v0.1 · **Owner:** Speech/ML · **Last reviewed:** not yet

### 1. Goals

- The student can ask by voice and hear the answer in an Indian English voice, with no internet.
- The first sound of the answer comes as early as possible: speak sentence 1 while the model is
  still writing sentence 3.
- Speech never makes the tutor unusable. If a speech model is missing, the tutor works by text and
  says why.
- The same pipeline works in any Chromium window (Chrome or Edge), and later in Electron if that
  is ever needed: speech input uses Chrome's on-device recognizer where its language pack is
  ready, and Sherpa in the backend everywhere else (ADR-0012). Speech output is in the backend.

### 2. Components

| Where | Component | Job |
|---|---|---|
| UI | `micCapture` + `pcm16-worklet` | Opens the mic, resamples to 16 kHz mono, sends 20 ms PCM16 frames |
| UI | `useTranscriber` | Owns one utterance: Chrome's recognizer when its pack is ready, otherwise the STT WebSocket to Sherpa; hands over to Sherpa if the recognizer fails (§5.4) |
| UI | `onDeviceSpeech` | Checks Chrome's on-device language pack, installs it on the first click, and picks the engine for each utterance (§5.4) |
| UI | `webSpeechCapture` | One utterance through Chrome's on-device recognizer (`processLocally`) |
| UI | `useTurn` + `turnMachine` | The turn state machine (§4); starts the answer stream |
| UI | `sentences.ts` | Splits the streaming answer into speakable sentences (the POC's `drainSentences`) |
| UI | `useTts` + `usePlayer` | Requests one WAV per sentence, prefetches the next, plays them back to back with Web Audio |
| Backend (`speech/providers/sherpa`) | Silero VAD | Detects speech start and end in the incoming audio |
| Backend (`speech/providers/sherpa`) | `SpeechToText` | sherpa-onnx NeMo Canary-180M-Flash in development and shipped profiles, decoded again while the student speaks for live text (§5.3) |
| Backend (`speech` component) | `speech_text.py` | Rewrites a sentence for speaking: numbers, units, formulas, symbols, markdown (§6) |
| Backend (`speech/providers/sherpa`) | `TextToSpeech` | sherpa-onnx VITS engine with the Piper voice `en_IN-indian_accent_60` |
| Backend (`speech` component) | `SpeechService` | Engine lifecycle, thread pool, limits, readiness. Reaches the engines only through the `SpeechToText` and `TextToSpeech` ports (14). |

### 3. A voice turn, end to end

```mermaid
sequenceDiagram
  autonumber
  actor S as Student
  participant UI as Tutor UI
  participant STT as tutor-api · speech
  participant T as tutor-api · turns
  participant O as Ollama
  participant TTS as tutor-api · TTS

  S->>UI: taps mic
  UI->>STT: WS open + start (16 kHz)
  STT-->>UI: ready
  loop while speaking
    UI->>STT: 20 ms PCM16 frames
  end
  STT-->>UI: speech_started
  Note over STT: 700 ms silence = end of speech
  STT->>STT: Whisper decodes the utterance (~0.3 s, estimate)
  STT-->>UI: final "Why does a compass needle move…"
  UI->>T: POST /sessions/{id}/turns (SSE)
  T-->>UI: turn.started
  T->>T: embed, search, fit excerpts (~70 ms)
  T-->>UI: retrieval.completed (sources)
  T->>O: /api/chat stream
  O-->>T: tokens
  T-->>UI: answer.delta …
  Note over UI: sentence 1 complete
  UI->>TTS: POST /speech/tts (sentence 1)
  TTS-->>UI: WAV (~0.7 s to synthesize)
  UI->>S: plays sentence 1
  UI->>TTS: POST /speech/tts (sentence 2, prefetched)
  O-->>T: last token
  T-->>UI: answer.completed
  UI->>S: plays remaining sentences
  UI->>T: POST /telemetry/turns (timings)
```

Typed questions skip steps 1–9. Everything after is identical, including the spoken answer when
the voice is on.

### 4. UI turn state machine

```mermaid
stateDiagram-v2
  [*] --> idle
  idle --> listening: tap mic
  listening --> transcribing: end of speech or tap Send
  listening --> idle: tap cancel / no speech in 10 s
  transcribing --> thinking: final transcript (non-empty)
  transcribing --> idle: empty transcript ("I didn't catch that")
  idle --> thinking: send typed question
  thinking --> answering: first answer.delta
  answering --> speaking: first sentence audio ready (voice on)
  answering --> idle: answer.completed (voice off)
  speaking --> idle: last clip finished and answer.completed
  thinking --> idle: error event / abort
  answering --> idle: tap stop (abort stream, stop audio)
  speaking --> idle: tap stop (stop audio)
  speaking --> listening: tap mic (barge-in: stop audio, abort stream)
```

The POC has `idle | listening | thinking | speaking | error` (`useTutorSession.ts`). v1 adds
`transcribing` and `answering` so the screen can say exactly what is happening. Errors are not a
state: they show a banner and return to `idle`.

**Half duplex.** The mic is closed while the tutor speaks. Laptop speakers are next to the
laptop mic, and an open mic would transcribe the tutor's own voice. Tapping the mic while the
tutor speaks stops the audio first (barge-in), then opens the mic.

### 5. Speech to text

#### 5.1 Audio capture (UI)

| Setting | Value | Why |
|---|---|---|
| `getUserMedia` constraints | `echoCancellation`, `noiseSuppression`, `autoGainControl` all on | Classrooms are noisy; the browser's processing is free |
| Sample rate sent | 16,000 Hz mono, PCM16 little-endian | What Whisper and Silero VAD expect; resampled in an AudioWorklet, not on the main thread |
| Frame size | 20 ms (320 samples, 640 bytes) | Low latency for VAD; small enough to never block |
| Mic permission | Requested on the first tap only | The Chrome profile `AI Tutor` remembers it for `127.0.0.1` |

#### 5.2 Endpointing (backend)

Silero VAD runs on every frame. The utterance ends at the first of:

- 700 ms of silence after speech (`speech_to_text.vad_min_silence_ms`). The POC used about 1.1 s; 700 ms
  is the starting point, tuned with real students in the pilot.
- The student taps Send (`stop` message).
- 30 s of speech (`speech_to_text.max_utterance_s`), Whisper's window.

Audio before `speech_started` is not decoded. A 300 ms pre-roll is kept so the first syllable is
not clipped.

#### 5.3 Recognition

The default engine is the sherpa-onnx **offline** recognizer with **Whisper base.en int8**, which
the team has already run through sherpa-onnx (commit `f35afe8`). It decodes each utterance once
at end of speech. That replaces the POC branch's approach of re-uploading the whole clip every
1.1 s for a rough live transcript, which decodes the same audio many times.

Whisper gives no partial text while the student speaks. The UI shows a listening animation and
a level meter instead. Canary supplies live partial text through the existing speech protocol.

**Choosing the model is decision D-2, settled by measurement in M1:**

| Gate | Threshold | How measured |
|---|---|---|
| Word error rate on Indian-accented student speech | ≤ 15 % | 150 recorded questions: 30 per class 8–12, read by students from 3+ regions, with subject vocabulary |
| Decode time per utterance | ≤ 0.5 s p90 for a 5 s question | Reference laptop, `speech_to_text.threads` = 2, while Ollama is idle |
| Resident memory | ≤ 250 MB | Peak working set with the model loaded |

The selected backend recognizer is NeMo Canary-180M-Flash, run through sherpa-onnx. The recorded
student speech test set is a project asset in `content/eval/stt/` with consent records, and should be
used for future model evaluations.

**NeMo Canary-180M-Flash, with live text (the development profile).** `speech_to_text.model =
"canary-180m-flash-int8"` runs NVIDIA's Canary-180M-Flash, int8, on sherpa-onnx's offline
recognizer. It decodes clips, not streams, so `speech/providers/sherpa/canary.py` produces live
text without an API change:

- From the start of speech, with 500 ms of pre-roll, the audio is decoded again at least every
  0.6 s, or every three times the last decode's duration if that is longer, so a slow laptop
  updates less often instead of falling behind. Each result goes out as a `partial`.
- Silero's 500 ms pause triggers a decode up to the end of speech, so the `final` is ready when
  `vad_min_silence_ms` of silence ends the dictation. Speech after a shorter pause joins the same
  decode, so a question with a pause in it is still one sentence.
- A window over 8 s is cut at its quietest 200 ms; the part before the cut is decoded once and kept.
- Each decode has 500 ms of silence on both sides. Audio the VAD found no speech in is never
  decoded: sherpa-onnx makes Canary write a word for any audio that is not digital silence.

An initial synthetic evaluation on 24 Indian-English questions measured 21 % word error rate and
correctly transcribed 21 of 48 Indian names and subject terms. The synthetic test is not a
substitute for evaluation on consented student recordings, which remain the release gate.

#### 5.4 Chrome's on-device recognizer first (UI, ADR-0012)

Before Sherpa (§5.3: Canary-180M-Flash in the development profile), the UI tries Chrome's own
recognizer, held to the laptop with `processLocally`, so the audio never leaves it. A browser
without `processLocally` is never used for speech: without it, Chrome sends the audio to Google's
servers. The recognizer needs a language pack. Chrome has
none for Indian English and matches packs by language, so the UI asks for `en-US`.

| The pack, as Chrome reports it | What happens |
|---|---|
| `available` | Chrome's recognizer takes the utterance |
| `downloadable`: on first use, and again after every Chrome restart | The student's first click or key press calls `install()`, which Chrome allows only from a gesture. A pack already on the laptop is back within milliseconds, offline too; a missing one downloads in the background (about 220 MB on disk), and fails offline |
| `downloading` | Sherpa, until the download ends |
| `unavailable`, or no `processLocally` (older Chrome, Firefox, Safari) | Sherpa |

Nothing waits for a download. A tap on the mic waits at most 1 s for an install it started itself,
which is enough for a pack already on the laptop. After a failed install, the mic tries again
after 2 minutes at the earliest, and on the first click once the laptop is back online.

When Chrome's recognizer will not start, Sherpa takes the same tap. When it fails mid-utterance,
Sherpa carries on after the words already heard, and every later utterance on that page uses
Sherpa. A missing pack or a refused microphone does not count as a failure of the recognizer.

Chrome's recognizer does not end the utterance at a pause: it ends on the student's second tap,
after 10 s without new words, or at 30 s, the length Sherpa takes at most. Each engine ends with
one `final`, after which the UI returns to `idle` with the words in the question box. After the
second tap the UI waits up to 5 s for that `final`: Chrome's recognizer sends it within 2 s, and
Canary decodes the words since its last decode first, which takes seconds on a slow laptop.

The backend never sees these utterances, so they are not in `stt_latency.jsonl`. In development
builds the console logs `[STT] engine` with the engine chosen and why.

### 6. Text to speech

#### 6.1 Sentence splitting (UI)

The UI already splits the streaming answer into sentences (`drainSentences` in the POC,
`MIN_SPEECH_CHARS` = 12). Keep it, with two rules:

- The first chunk is spoken as soon as it is a complete sentence, however short, so the first
  sound comes early.
- Later chunks merge very short sentences so the gaps between clips are not choppy.

Markdown (`**`, `#`, bullets) is removed before sending. The backend removes it too, as a safety net.

#### 6.2 Speech text normalization (backend)

Science and maths text reads badly if spoken literally. `ai_tutor/speech/speech_text.py` rewrites each
sentence before synthesis. It is pure Python, has no I/O, and has a table-driven unit test per rule.

| Input | Spoken as | Rule |
|---|---|---|
| `H2O`, `CO2`, `CuSO4` | "H two O", "C O two", "C u S O four" | Chemical formulas: letters spelled, digits read |
| `9.8 m/s²` | "9.8 metres per second squared" | SI units and powers |
| `25 °C`, `1.5 V`, `3 kg` | "25 degrees Celsius", "1.5 volts", "3 kilograms" | Common units |
| `x² + 2x = 0` | "x squared plus 2 x equals 0" | Simple algebra |
| `Fig. 4.2`, `Eq. (3)`, `p. 58` | "figure 4.2", "equation 3", "page 58" | Textbook abbreviations |
| `→`, `≥`, `≈`, `±` | "gives", "greater than or equal to", "approximately", "plus or minus" | Symbols |
| `e.g.`, `i.e.`, `etc.` | "for example", "that is", "et cetera" | Abbreviations |
| `[1]`, `**bold**`, `` `code` `` | (removed) | Citations and markdown |

The on-screen answer is never changed; only the spoken copy is.

#### 6.3 Synthesis

- `POST /api/v1/speech/tts` with one sentence (≤ 600 characters) returns a WAV: mono, 16-bit,
  22,050 Hz for the default voice.
- Engine: sherpa-onnx VITS with the Piper model `navgurukul-ai/Indian_accent_60` (63.5 MB,
  espeak `en-us` phonemes, one speaker). `text_to_speech.length_scale` = 1.2 as the voice config ships;
  1.2 speaks about 20 % slower than 1.0, so try 1.0–1.1 in the pilot.
- `text_to_speech.threads` = 1: synthesis runs while Ollama is still writing, and both share 4 cores.
- Budget: ≤ 0.7 s to synthesize a 15-word sentence on the reference laptop. The POC measured
  about 0.7 s per sentence for a Piper Hindi voice through sherpa-onnx. Re-measure for this voice in M1.

#### 6.4 Playback (UI)

- One `AudioContext`, created on the first tap (browsers block audio that a click did not start).
- Clips are decoded and scheduled back to back on the context's clock, so there are no gaps from
  JavaScript timers. This is the POC branch's `useBackendTts` approach.
- Prefetch: while clip *n* plays, clip *n+1* is already requested. At most 2 requests in flight.
- Stop: cancels pending requests, stops the source nodes, and empties the queue in one call.

### 7. Failure handling

| Failure | What the student sees | Behaviour |
|---|---|---|
| Mic permission denied | "Allow the microphone to ask by voice. You can still type." | Text input stays available |
| STT model missing or failed to load | Mic button disabled with a tooltip | `/ready` shows `stt: unavailable` with a hint |
| Empty transcript | "I didn't catch that. Try again, a little closer to the laptop." | Back to `idle`, nothing sent |
| STT socket drops mid-utterance | Same message as an empty transcript | No retry; the student taps again |
| Chrome's language pack missing or still downloading | Nothing: Sherpa takes the utterance | The first click installs the pack; the next utterance after it is in uses Chrome's recognizer (§5.4) |
| Chrome's recognizer fails mid-utterance | Nothing: the words so far stay in the box | Sherpa carries on; Chrome's recognizer is not used again until the app is reopened |
| TTS model missing | Answers are shown, not spoken. Voice toggle disabled. | `/ready` shows `tts: unavailable` |
| One clip fails to synthesize | That sentence is skipped silently and logged | Playback continues with the next clip |
| Student closes the window mid-answer | – | Stream aborts, generation stops, the turn is stored as `cancelled` |

### 8. Performance budget for a voice turn

Targets on the reference laptop, p50. The first two rows are `stt_final_ms`; the rest add up to
the `first_audio_ms` target (≤ 6.0 s) in 01 §5.1.

| Segment | Budget | Notes |
|---|---|---|
| End-of-speech silence | 0.7 s | Fixed by `speech_to_text.vad_min_silence_ms` |
| Final decode | 0.3–0.5 s | Gate in §5.3 |
| Retrieval | 0.1 s | Measured 61–75 ms |
| Time to first token | 4.0–4.5 s | Measured 4.46 s mean on 5 Oct |
| First sentence complete | 0.3–0.6 s | About 20–40 characters at about 15 ms each |
| First clip synthesized | 0.5–0.7 s | §6.3 |
| **Student stops speaking → first sound** | **≈ 6.5–7 s** | |

The time to first token dominates. Improvements there (D-1, prompt size, cache reuse) are worth
more than any speech optimization.

### 9. Adding Indian languages later

Out of scope for v1, but nothing in this design blocks it:

- STT: sherpa-onnx already runs AI4Bharat IndicConformer for Hindi and Marathi (branch
  `aibharat-stt`, ~470 MB fp32; int8 roughly doubles the Hindi error rate, 16 % to 30 %).
- TTS: Piper has a Hindi voice (`hi_IN-priyamvada`); Marathi, Tamil and Telugu have none.
- The protocol already carries `language`; the engines become per-language adapters, chosen by
  the session's profile.
- The memory budget is the real constraint: a second STT model does not fit alongside the current
  stack on an 8 GB laptop. It would need on-demand loading by language.

## 05 · RAG and ingestion

> **Status:** Draft v0.1 · **Owner:** Content and ingestion, with backend · **Last reviewed:** not yet

**Current implementation:** the student-library backend now uses the bundled
`intfloat/multilingual-e5-small` snapshot (384 dimensions, `query: ` / `passage: ` prefixes)
and sqlite-vec, rather than the nomic model in the original draft below. Library upload/job
routes run ingestion asynchronously on one worker thread, with durable SQLite job snapshots,
polling/SSE, cooperative cancellation and atomic publication of chunks/vectors.
`POST /api/v1/rag/retrieve` exposes retrieval independently. The development profile's
`knowledge_base.provider = "local"` adapts this same index to the async tutor retrieval port:
uploaded books feed Ollama prompts and streamed source citations without blocking the event
loop. The composition root owns one index and ingestion worker and closes them after use.
The sample provider remains available in the test profile only, alongside the fake chat model.
Embedding failures use `EMBEDDING_MODEL_UNAVAILABLE`; Ollama failures retain `LLM_UNAVAILABLE`
and `LLM_TIMEOUT`. Both use the shared problem envelope and request ID.
The current E5 API distance default is 0.9; tutor retrieval uses the profile's 0.17 cutoff and
two passages. E5 puts every chunk close to every query: on one Class 9 Science chapter (Structure
of the Atom), answerable questions scored 0.11–0.18 and off-topic ones 0.15–0.22. The earlier 0.7
cutoff let everything through, so the UI cited unrelated pages for questions the library cannot
answer. At 0.17 most off-topic questions get no passage, at the cost of the odd answerable one;
re-calibrate on more books. `rag.searched` logs the nearest distances, rejected ones included. The
nomic cutoff below does not apply to E5. See the repository README and `openapi.yaml` for the
implemented scope.
Curated-library composition, worker-process timeouts and turn-priority scheduling remain planned.

### 1. Two libraries, one search

| | Curated library | Student library |
|---|---|---|
| File | `ProgramData\AITutor\content\current\library.db` | `ProgramData\AITutor\state\user-library.db` |
| Contents | CBSE Class 8–12 textbooks chosen by the content team | PDFs a student added on this laptop |
| Built by | The corpus build pipeline on a build machine (§6) | The on-device ingestion pipeline (§4) |
| Opened as | Read-only (`mode=ro` URI) | Read-write |
| Replaced by | Content updates | Never. It survives app and content updates. |
| Deletable from the UI | No (`BOOK_READ_ONLY`) | Yes |

Both use the same schema (06 §2) and **must** be embedded with the same model. Each file stamps
its embedding model, dimensions and schema version in its `meta` table. At startup the backend
compares both stamps with the profile's embedding model (14 §8). A mismatch in the curated library makes it
unavailable (`EMBEDDING_MODEL_MISMATCH`). A mismatch in the student library starts a re-embed job
(§4.6), because the student's books must not silently stop answering after an update that changes
the embedding model.

Why two files: see ADR-0005. In short, a content update replaces the curated file, and student
books in the same file would be deleted with it.

### 2. Retrieval

Every box below is a port, a step of the default `composed` RAG provider, or the tutor component's
context building. Which parts can be swapped, and how, is in 14 §4.

```mermaid
flowchart LR
  q["Question"] --> e["Embed<br/>nomic-embed-text<br/>'search_query:' prefix"]
  e --> c["KNN in curated library<br/>grade partition, subject filter, k=2"]
  e --> s["KNN in student library<br/>grade partition, subject filter, k=2"]
  c --> m["Merge by cosine distance<br/>keep best 2"]
  s --> m
  m --> f["Drop hits with distance > 0.42"]
  f --> sh["Shorten each passage to ≤ 600 chars<br/>around the query terms"]
  sh --> b["Fit total ≤ 1,000 chars<br/>cut the tail, don't drop"]
  b --> ctx["Context block<br/>+ sources for the UI"]
```

| Parameter | Value | Profile key | Evidence |
|---|---|---|---|
| Embedding model | nomic-embed-text, 768 dims, cosine | `embedding_model.model` (the provider reports the dimensions) | English-only scope; 0.35 GiB resident. bge-m3 does not fit the memory budget (POC `pins.json` note). |
| Chunks per library | 2 | `knowledge_base.k` | A 600-character passage adds roughly 1.5 s before the first word (~2.4 ms per prompt character, measured 23 Sep) |
| Distance cut-off | 0.42 | `knowledge_base.max_distance` | Calibrated on a Class 9 Science chapter: answerable questions scored 0.12–0.34, off-topic ones 0.50–0.58. Re-measure if the embedding model changes. |
| Passage limit | 600 chars | `context.passage_max_chars` | |
| Context budget | 1,000 chars | `context.budget_chars` | Raised from 800 once the tail was cut instead of dropped (commit `792d7b3`) |
| Grade filter | Session grade, as the vec0 partition key | – | A Class 9 question searches only Class 9 vectors |
| Subject filter | Session subject, as a vec0 metadata column | – | New in v1; the POC filtered by grade only |

**Follow-ups.** v1 searches every question on its own. The POC's word test
(`rag/followup.py`), carried over at first, was removed on 8 Oct. It counted any question holding
a word such as "it", "that" or "one" as a follow-up, so "What is photosynthesis and why is it
important?" was searched with the previous topic in front. Until D-9 settles a replacement, a
question that leaves its topic in the last turn ("How can we reduce it?") is searched without
that topic, which is the exp004 failure: it retrieved soil erosion and the balanced-diet pyramid.

Passages already sent in the previous turn keep exactly the same shortened text
(`session.excerpts`), so when retrieval returns the same passages the excerpt block is
byte-identical. An identical prefix is what a cache-reusing model can skip re-reading. The POC
measured follow-ups at 1.2–1.6 s to first word when the block was reused, against 3.8 s when it
was not (18 Sep, qwen2.5:1.5b). qwen3.5 gets nothing from this layout, as below.

**Cache reuse, as measured.** What decides whether a prompt is read again:

- Ollama reuses its cache only for a token-identical prefix, and the tokens a model generated are
  in the cache too. A prompt that is exactly the last prompt, plus its answer, plus a new message
  makes the engine read only the new message: qwen2.5:1.5b saved 91–93% of the prefill (dev Mac,
  8 Oct), and the POC's template probe 94%.
- qwen3.5 cannot rewind its recurrent (Gated DeltaNet) layers, so a prompt that differs from the
  last one anywhere before its end is read in full, however much it shares. That is what the
  single-turn layout above produces: 0% saved on the reference laptop (EXP-008), 3% on the dev Mac.
- qwen3.5 can carry its state forward, though. On the dev Mac a replayed conversation sent as exact
  ChatML text saved 91%, like qwen2.5. Through `/api/chat` the same replay saved only 45% (69% on
  a third turn): Ollama's built-in qwen3.5 renderer drops the empty think block from a replayed
  answer, so the prompt stops matching where that answer starts. Putting the block in the message,
  or sending an empty `thinking` field, changed nothing. Getting it back means raw prompts from the
  Ollama provider or a derived model with a plain template, as the POC did for Qwen3.
- `prompt_tokens` (Ollama's `prompt_eval_count`) is the whole prompt, cached tokens included: it
  was the same warm and cold. Reuse shows only in `prefill_ms`, per prompt token: about 10 ms cold
  on the reference laptop, a fraction of that when the prefix was reused.

The dev Mac numbers are medians of three runs with Ollama 0.32.15, the reference laptop's version,
and are unconfirmed on the reference laptop, where Mac cache numbers have misled before (EXP-008).

**Cost.** Search is about 1.7 ms over 5,091 chunks (measured). It grows linearly, and the
grade partition keeps each search to one class's books, so the CBSE corpus stays in single-digit
milliseconds. The embedding call is most of `retrieval_ms`.

### 3. The prompt

Built by `ai_tutor/tutor/prompts.py` from the profile's template set, which is `poc-v1`, the
only set today (in the POC, `services/tutor.py`). The wording is data in
`ai_tutor/tutor/templates/poc-v1/`:

- `system.txt` is the persona and the style rule: simple words, English, never invent facts, and
  5 to 6 plain sentences of about 100 words. It asks for what the thing is, then how or why it
  happens, one everyday example, and one sentence inviting further thought, with no headings,
  labels or lists. It names the session's class and subject.
- `context.txt` tells the model to use the student's textbook excerpts when relevant, preferring
  their wording and examples to its own knowledge, and is followed by the excerpts.

The excerpts follow the persona in the system message. The question is the whole student message:

```text
[system]  Patient tutor for a Class 10 student. Subject: Science. …    ← the same every turn
          Use the student's textbook excerpts when relevant, …
          [1] Science, Class 10 - Magnetic field and field lines - pp. 196-197
          <passage 1>

          [2] Science, Class 10 - Right-hand thumb rule - p. 199
          <passage 2>
[user]    Why does a compass needle move near a wire carrying current?
```

The persona is identical for every question of a session, so a cache-reusing model keeps it. With
no excerpts, the preamble is left out too. The excerpts never sit beside the question: when the
POC carried follow-ups, excerpts there drowned them out (5 of 12 follow-ups answered from the
conversation, against 11 of 12 with the excerpts in the system message; qwen3.5:2b on the
reference laptop). There is never an assistant turn. Every question is sent this way, follow-ups
included: no earlier turn reaches the prompt (D-9).

`tutor/tests/test_prompts.py` pins the layout and builds every template set. Changing it is a
latency change and needs a measurement (02 §11).

### 4. On-device ingestion (student books)

Reading, cleaning and chunking a PDF is done by the `textbook-ingest` library.
[13](#13--textbook-ingest-library) is its reference: stages, API, options, errors and command line.
This section covers what the app does around it.

#### 4.1 Pipeline

```mermaid
flowchart TB
  up["POST /library/books<br/>file, grade, subject, title"] --> v1{"PDF magic bytes?<br/>≤ 80 MB?"}
  v1 -- no --> r1["415 / 413"]
  v1 -- yes --> tmp["Stream to state/uploads/tmp<br/>SHA-256 while writing"]
  tmp --> dup{"SHA-256 in either library?"}
  dup -- yes --> r2["409 BOOK_DUPLICATE"]
  dup -- no --> job["Create job: queued<br/>keep file as state/uploads/sha256.pdf<br/>202 + job"]
  job --> q[["Job queue<br/>one job at a time"]]
  q --> w["Worker process<br/>below-normal priority, 900 s limit"]
  subgraph ti["DocumentParser: textbook-ingest, in the worker (13)"]
    x1["extract"] --> x2["fidelity<br/>reject scans and unmapped fonts"] --> x3["repair"] --> x4["profile<br/>learn this book's furniture"] --> x5["strip"] --> x6["reflow"] --> x7["chunk<br/>~700 chars, tables separate"]
  end
  w --> ti
  ti --> g{"Quality gate<br/>chunks > 0, pages ≤ 600"}
  g -- fail --> jf["job failed<br/>BOOK_UNREADABLE / BOOK_TOO_LONG + hint"]
  g -- pass --> bk["Insert book, status 'ingesting'"]
  bk --> emb["Embed in batches of 16<br/>wait while a turn is running"]
  emb --> idx["Insert chunks + vectors"]
  idx --> act["Set book 'active'<br/>job done"]
  emb -- error or cancel --> rb["Delete the book's rows<br/>job failed / cancelled"]
```

#### 4.2 Job states

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> validating: worker free
  validating --> extracting: PDF opens, page count OK
  validating --> failed: BOOK_TOO_LONG, encrypted
  extracting --> embedding: chunks produced
  extracting --> failed: BOOK_UNREADABLE, INGEST_TIMEOUT
  embedding --> indexing: all batches embedded
  embedding --> embedding: paused while a turn runs
  indexing --> done: book active
  embedding --> failed: LLM_UNAVAILABLE
  queued --> cancelled: cancel
  validating --> cancelled: cancel
  extracting --> cancelled: cancel
  embedding --> cancelled: cancel
  done --> [*]
  failed --> [*]
  cancelled --> [*]
```

`paused` is a flag on the job, not a state, so progress events keep their meaning: the UI shows
"Waiting for your question to finish…".

#### 4.3 Why a worker process

PDFs from students are untrusted, and parsing them is CPU-heavy and synchronous. Running
`textbook_ingest.ingest` in a separate process (ADR-0007):

- keeps the API's event loop responsive. The POC ran it in a thread, so it competed with the
  event loop for the GIL.
- lets the parent kill it on timeout or cancel (`process.terminate()`), which a thread cannot do.
- isolates crashes: a malformed PDF cannot take down the API.
- lets it run at below-normal OS priority, so the chat model wins the CPU.

Implementation (`ai_tutor/ingestion/worker.py`): one `multiprocessing` child per job (`spawn` start
method), started with the PDF
path and the profile's `[document_parser]` section; it loads the parser provider from the
registry. It returns the chunks and warnings through a pipe. Embedding and
database writes stay in the API process, which already owns the Ollama client and the governor.

#### 4.4 Quality gate and student-facing errors

`textbook_ingest` raises `UnusableBook` with a reason, a `code` and a hint when it cannot read a
book. The parser provider maps each code (13 §8) and the hint is rewritten for a student:

| Cause | Code | Hint shown to the student |
|---|---|---|
| Scanned or image-only PDF | `BOOK_UNREADABLE` | "This PDF is a scan. Use the digital copy from the NCERT website or your school." |
| Fonts with no text map (the text extracts as symbols) | `BOOK_UNREADABLE` | "This PDF's text can't be read. Try a different copy of the book." |
| Encrypted or password-protected | `BOOK_UNREADABLE` | "This PDF is locked. Use an unlocked copy." |
| More than 600 pages | `BOOK_TOO_LONG` | "Split the book into parts and add each part." |
| Parsing took longer than 15 minutes | `INGEST_TIMEOUT` | "This PDF took too long to read. Try a smaller part of the book." |
| Some chapters unreadable | warning `CHAPTER_SKIPPED` | Shown on the book card: "Chapters 4 and 7 could not be read." |

A book that ingests with chapters missing still becomes active, but the warning is shown on the
book card. A book that looks fine but cannot answer from half its chapters is the failure most
worth surfacing (comment in `services/rag/ingest.py`).

#### 4.5 Resources

- One job at a time, FIFO. Ingestion never runs two model calls alongside a turn.
- Before each embedding batch the job waits for `governor.idle()` (02 §6).
- Worker memory is not yet measured for a large book. M2 measures the peak working set of the
  worker on the largest CBSE PDF. If it does not fit next to the chat model, ingestion is allowed
  only while the tutor is idle, or the worker processes the book chapter by chapter.

#### 4.6 Recovery and maintenance

- **Startup.** Books left in `ingesting` are deleted. Jobs left in a non-terminal state are marked
  `failed` with `INGEST_INTERRUPTED` and the hint "Add the book again". Their stored PDF makes a
  one-tap retry possible.
- **Original PDFs** are kept in `state\uploads\{sha256}.pdf` so books can be re-ingested when
  `textbook-ingest` improves or the embedding model changes. Whether to keep them is decision D-5.
- **Re-embed job.** When the student library's embedding stamp does not match the configured
  model, a system job re-embeds every chunk from its stored text, without re-parsing. It reports
  progress like any other job.

### 5. Writing to the libraries safely

- Both libraries use WAL mode, so a search can read while ingestion writes.
- A book's chunks are inserted in batches, but the book only becomes searchable when its status
  flips to `active` in one statement at the end. Retrieval filters on `status = 'active'`.
- Deleting a book deletes its chunks (foreign-key cascade) and its vectors (explicitly: vec0
  tables do not take part in cascades, as `store.py` notes).
- **Never copy a live SQLite database file.** Use the SQLite backup API. The POC once shipped 16
  of 327 chunks because `shutil.copy2` copied a WAL database without its WAL file.

### 6. The curated CBSE corpus

#### 6.1 Catalog

The content team owns `content/catalog/cbse-2026.yaml`. It is the single source of truth for
what ships:

```yaml
corpus_id: cbse
corpus_version: cbse-2026.1
board: CBSE
session: 2026-27
books:
  - book_id: cbse-2026-g10-science
    grade: 10
    subject: science
    title: "Science, Class 10"
    part: null
    edition: "NCERT, reprint 2026-27"
    files: ["jesc101.pdf", "jesc102.pdf"]   # chapter PDFs, in order
    sha256: ["…", "…"]
    phase: A
  - book_id: cbse-2026-g12-physics-p1
    grade: 12
    subject: physics
    title: "Physics Part I, Class 12"
    part: 1
    edition: "NCERT, reprint 2026-27"
    files: ["leph101.pdf", "…"]
    phase: A
subjects:
  science: Science
  mathematics: Mathematics
  physics: Physics
  chemistry: Chemistry
  biology: Biology
  social-science: Social Science
  english: English
```

#### 6.2 Scope, in two phases

| Phase | Classes | Subjects | Books (estimate) |
|---|---|---|---|
| A | 8, 9, 10 | Science, Mathematics | 6 |
| A | 11, 12 | Physics, Chemistry, Biology, Mathematics | 13 (Physics and Chemistry are two parts each; Class 12 Mathematics too) |
| B | 8, 9, 10 | Social Science, English | ~10 |
| B | 11, 12 | Commerce and Humanities subjects, English | ~12 |

Phase A ships first because a tutor is asked about Science and Mathematics most. The exact title
list follows the NCERT editions CBSE prescribes for the 2026–27 session; the content team confirms
it, because NCERT has been replacing middle-school books with new editions.

Size estimate for both phases: about 40 books × ~800 chunks ≈ 32,000 chunks (the POC averaged 730
chunks per book). That is roughly 100 MB of float32 vectors plus 25 MB of text, so a content update
grows from today's 5.6 MB packed to about 100 MB. If that is too large for school links, sqlite-vec's
int8 vectors cut the vector size by 4×; adopt them only if the retrieval evaluation shows no loss.

#### 6.3 Build pipeline

```mermaid
flowchart LR
  cat["catalog yaml"] --> fetch["Fetch PDFs<br/>verify SHA-256"]
  fetch --> dry["Dry run<br/>textbook-ingest --profile-only<br/>per book"]
  dry --> ing["Ingest<br/>same IngestOptions<br/>as the device"]
  ing --> rep["Ingestion report<br/>pages, chunks, skipped,<br/>tables, warnings"]
  ing --> embed["Embed<br/>pinned embedding model"]
  embed --> db["Write library.db<br/>SQLite backup API"]
  db --> ev1["Retrieval eval<br/>gold questions per<br/>grade and subject"]
  db --> ev2["Groundedness eval<br/>existing harness"]
  rep --> gate{"All gates pass?"}
  ev1 --> gate
  ev2 --> gate
  gate -- no --> fix["Fix ingestion or exclude book<br/>with a recorded reason"]
  gate -- yes --> pkg["Content package<br/>library.db + manifest.json<br/>corpus_version, SHA-256"]
```

- **One chunking code path.** The build loads the same `DocumentParser` provider with the same
  profile section as the device worker, so a book ingested centrally and the same book ingested
  by a student chunk identically (13 §6).
- **Dry runs** use the library's command line with `--overlap 105`, so they match what the app
  ingests (13 §7).
- **Build machine.** Any fast machine. Embedding about 32,000 chunks takes minutes there,
  against most of a working day on a low-end laptop (`store.py` docstring).
- **Gates** (thresholds in 10 §6): no skipped chapters in curated books, retrieval hit rate and
  groundedness at or above the last release, and a subject teacher's spot check of 10 random
  chunks per book.
- **Gold questions** live in `content/eval/` per grade and subject: at least 20 per
  grade-subject in Phase A, each with the expected book and page range. The POC's sets in
  `docs/groundedness/` move there.

#### 6.4 Known extraction risks for Classes 11–12

`textbook-ingest` was built and measured on Class 1–10 books from two publishers. Senior
secondary STEM books are new territory (13 §10 lists the library's known gaps):

| Risk | Why it matters | First check (M3, week 1) |
|---|---|---|
| Equations | Physics, Chemistry and Mathematics are full of equations that PDFs often encode in symbol fonts. They may extract as garbage or vanish. | `--profile-only` on every Phase A book; count fidelity warnings per chapter |
| Tables | Tables used to flatten into prose (ingestion review, 21 Sep). | Check `kind = table` chunk counts against the book |
| Exercises | Leaked exercise questions crowd out explanations in retrieval. | Exercise-page ratio report per book |
| Small model and numericals | A 1.5–2B model is weak at multi-step calculation even with the right passage. | Gold set includes numericals; report them separately |

If equations cannot be extracted reliably, the product decision is to scope v1 answers to
conceptual questions and say so in the UI. That is an open risk (R-3 in the delivery plan).

## 06 · Data model

> **Status:** Draft v0.1 · **Owner:** Backend lead · **Last reviewed:** not yet

### 1. Stores

| File | Engine | Owner | Written by | Size (estimate) |
|---|---|---|---|---|
| `content\current\library.db` | SQLite + sqlite-vec | Content team | Corpus build pipeline, never the laptop | ~130 MB for both CBSE phases (05 §6.2) |
| `state\user-library.db` | SQLite + sqlite-vec | Student | On-device ingestion | ~3–4 MB per student book |
| `state\state.db` | SQLite | Student | tutor-api | < 50 MB a year |
| `state\uploads\{sha256}.pdf` | Files | Student | Upload handler | Up to 80 MB each |
| `logs\*` | Text, CSV | Support | All components | Rotated (08 §6) |

All paths are relative to `C:\ProgramData\AITutor\`.

### 2. Library databases

The curated and student libraries share one schema. Schema version 3 is the POC's version 2
plus catalog fields (`book_key`, `board`, `part`, `edition`, `source`), a book `status`, and two
chunk fields that `textbook-ingest` already produces (`kind`, and `chapter` when known).

```mermaid
erDiagram
  META {
    text key PK
    text value
  }
  BOOKS ||--o{ CHUNKS : contains
  CHUNKS ||--|| CHUNK_VECTORS : "embedded as"
  BOOKS {
    integer id PK
    text book_key UK "cbse-2026-g10-science or s-3fa94c0be21d"
    text title
    text board "CBSE"
    integer grade "8-12"
    text subject "catalog id"
    integer part "nullable"
    text edition "nullable"
    text source "curated or student"
    text status "ingesting, active, failed"
    text sha256 UK
    integer pages
    integer chunk_count
    text warnings_json
    text created_at
  }
  CHUNKS {
    integer id PK
    integer book_id FK
    integer ordinal
    text chapter
    text heading
    text kind "prose, table, summary"
    integer page_start
    integer page_end
    text text
  }
  CHUNK_VECTORS {
    integer chunk_id PK
    integer grade "partition key"
    text subject "metadata column"
    blob embedding "float32 x 768, cosine"
  }
```

```sql
-- library schema v3 (curated and student libraries)
create table meta (
  key   text primary key,
  value text not null
);
-- keys (the index manifest, 14 §8): schema_version, embedder_id, dims, parser_id, parser_options,
--       index_provider, profile, corpus_id, corpus_version, built_at, builder_version

create table books (
  id            integer primary key autoincrement,
  book_key      text    not null unique,
  title         text    not null,
  board         text    not null default 'CBSE',
  grade         integer not null check (grade between 1 and 12),
  subject       text    not null,
  part          integer,
  edition       text,
  source        text    not null check (source in ('curated', 'student')),
  status        text    not null default 'ingesting'
                        check (status in ('ingesting', 'active', 'failed')),
  sha256        text    not null unique,
  pages         integer not null,
  chunk_count   integer not null default 0,
  warnings_json text    not null default '[]',
  created_at    text    not null
);
create index idx_books_grade_subject on books(grade, subject, status);

create table chunks (
  id         integer primary key autoincrement,
  book_id    integer not null references books(id) on delete cascade,
  ordinal    integer not null,
  chapter    text    not null default '',
  heading    text    not null default '',
  kind       text    not null default 'prose' check (kind in ('prose', 'table', 'summary')),
  page_start integer not null,
  page_end   integer not null,
  text       text    not null
);
create index idx_chunks_book on chunks(book_id, ordinal);

create virtual table chunk_vectors using vec0(
  chunk_id  integer primary key,
  grade     integer partition key,
  subject   text,
  embedding float[768] distance_metric=cosine
);
```

Rules:

- The schema check allows grades 1–12 so the store stays general; the catalog and the API
  restrict v1 to 8–12.
- `chunk_vectors` takes no part in cascades. Deleting a book must delete its vectors explicitly,
  in the same transaction.
- Search must join `books.status = 'active'`, so a book still being ingested is never returned.
- `subject` is duplicated into `chunk_vectors` so the KNN can filter on it inside the virtual
  table instead of filtering afterwards, which would silently return fewer than *k* hits.
- `embedder_id` and `dims` in `meta` must match the profile's embedder (14 §8).

### 3. State database

```mermaid
erDiagram
  SESSIONS ||--o{ TURNS : has
  SESSIONS {
    text id PK "32 hex"
    integer grade
    text subject
    text language "en-IN"
    text display_name "nullable"
    text created_at
    text updated_at
  }
  TURNS {
    text id PK "32 hex"
    text session_id FK
    integer seq
    text question
    text input_mode "voice or text"
    text answer "nullable"
    text status "streaming, completed, cancelled, failed"
    text sources_json
    text model
    integer prompt_tokens
    integer completion_tokens
    integer retrieval_ms
    integer ttft_ms
    integer total_ms
    text created_at
    text completed_at
  }
  INGEST_JOBS {
    text id PK "32 hex"
    text book_key "in user-library.db"
    text filename
    text title
    integer grade
    text subject
    text sha256
    text status
    text stage_detail
    integer pages
    integer chunks_total
    integer chunks_done
    text warnings_json
    text error_code
    text error_detail
    text error_hint
    text created_at
    text started_at
    text finished_at
  }
```

```sql
-- state schema v1
create table meta (
  key   text primary key,
  value text not null
);

create table sessions (
  id           text primary key,
  grade        integer not null,
  subject      text    not null,
  language     text    not null default 'en-IN',
  display_name text,
  created_at   text    not null,
  updated_at   text    not null
);

create table turns (
  id                text primary key,
  session_id        text    not null references sessions(id) on delete cascade,
  seq               integer not null,
  question          text    not null,
  input_mode        text    not null check (input_mode in ('voice', 'text')),
  answer            text,
  status            text    not null
                    check (status in ('streaming', 'completed', 'cancelled', 'failed')),
  sources_json      text    not null default '[]',
  model             text    not null,
  prompt_tokens     integer,
  completion_tokens integer,
  retrieval_ms      integer,
  ttft_ms           integer,
  total_ms          integer,
  created_at        text    not null,
  completed_at      text,
  unique (session_id, seq)
);

create table ingest_jobs (
  id            text primary key,
  book_key      text,
  filename      text    not null,
  title         text    not null,
  grade         integer not null,
  subject       text    not null,
  sha256        text    not null,
  status        text    not null check (status in
                ('queued', 'validating', 'extracting', 'embedding', 'indexing',
                 'done', 'failed', 'cancelled')),
  stage_detail  text    not null default '',
  pages         integer,
  chunks_total  integer,
  chunks_done   integer not null default 0,
  warnings_json text    not null default '[]',
  error_code    text,
  error_detail  text,
  error_hint    text,
  created_at    text    not null,
  started_at    text,
  finished_at   text
);
create index idx_jobs_status on ingest_jobs(status, created_at);

create table memory_domain (
  code         text primary key,
  label        text not null,
  active       integer not null default 1
);

create table student_memory (
  memory_id     text primary key,
  profile_id    text not null references profiles(profile_id) on delete cascade,
  kind          text not null check (kind in
                ('interest','preference','goal','strength','difficulty','activity','event','note')),
  norm_key      text not null,
  value         text not null,
  persistence   text not null check (persistence in ('persistent','temporary')),
  status        text not null check (status in ('candidate','active','expired','deleted')),
  confidence    real not null check (confidence between 0 and 1),
  domain        text not null default 'unclassified' references memory_domain(code),
  domain_source text not null check (domain_source in ('lexicon','llm','user','unclassified')),
  evidence_count integer not null default 1,
  source_turn_id text references turns(turn_id) on delete set null,
  first_seen_at text not null,
  last_seen_at  text not null,
  expires_at    text,
  created_by    text not null check (created_by in ('llm','rule','user')),
  unique (profile_id, kind, norm_key)
);
create index idx_student_memory_profile_domain_status
  on student_memory(profile_id, domain, status);

create table memory_extraction_job (
  job_id         text primary key,
  profile_id     text not null references profiles(profile_id) on delete cascade,
  turn_id        text not null unique references turns(turn_id) on delete cascade,
  status         text not null check (status in ('pending','done','failed','skipped')),
  attempts       integer not null default 0,
  prompt_version text,
  created_at     text not null
);
create index idx_memory_job_status
  on memory_extraction_job(status, created_at);
create index idx_memory_job_created_at
  on memory_extraction_job(created_at);
```

What is deliberately not stored:

- No student identity. `display_name` is optional, is shown on screen only, and is never logged.
- No audio. Microphone audio exists only in memory for the length of one utterance.
- No prompts in packaged builds (02 §10).

`sources_json` stores the citation list as the API returns it, so history can show where an old
answer came from even after a student deletes the book.

### 4. Session memory versus history

The tutor has **no conversational memory** in v1: each question is searched and asked on its
own, and earlier answers are never replayed (D-9). Replaying whole chat turns failed three ways on
a 1.5B model in the POC. A replay that extends the last prompt exactly is nearly free to read
(05 §2), but how a small model answers with one is unmeasured. `turns` is **history for the
student to read**, not context for the model. Changing that is a prompt design change with a
latency cost (02 §11).

**Student memory is separate from chat context.** The online provider may extract durable
profile facts from a completed turn, but stage 1 does not inject them into the tutor system
prompt. Profile reads use active, persistent memory rows; `TurnService.profile_for_prompt()`
still exposes only user-owned profile values to prompt construction. The offline provider is
unchanged and memory extraction is disabled in the test profile.

An extraction job is idempotent by `(profile_id, turn_id)`. It waits until the stream ends,
then observes `memory.quiet_seconds`; gateway refusals are retried up to `memory.max_attempts`.
The per-minute limit and refusal backoff are in-process, while the daily attempt budget is
computed from persisted job attempts for the local day. Failed jobs never modify
`student_memory`. Startup skips stale pending jobs and expires due temporary/inferred rows.

The domain lexicon is versioned as `student-memory-domains-v1`. Every lexicon match wins over
a model answer; an accepted model domain requires an allowed code and confidence at least
0.7; otherwise the row stays `unclassified`. `domain_source='user'` corrections are never
overwritten by a later lexicon or extraction pass.

### 5. Migrations

- Each database has numbered, forward-only SQL files, owned by the provider that writes it:
  `ai_tutor/rag/providers/sqlite_vec/migrations/0003_catalog_fields.sql`,
  `ai_tutor/storage/providers/sqlite/migrations/0001_init.sql`, and so on.
- On startup the backend reads `meta.schema_version` of `state.db` and `user-library.db`, applies
  newer files in one transaction each, and records the new version. A failed migration stops
  startup with a clear log line; the launcher shows it.
- **The curated `library.db` is never migrated on a laptop.** The backend declares the range of
  library schema versions it can read. A content package outside that range is refused
  (`LIBRARY_UNAVAILABLE`, hint "Install the matching app update"). The update tooling installs app
  and content in an order that never produces this.
- POC laptops are reinstalled, not migrated. Their single `library.db` mixes both kinds of book.
- Tutor SQLite migrations are applied in `_MIGRATIONS` inside the tutor storage provider.
  Migration v9 rebuilds `student_memory` and `memory_extraction_job`, folds v7/v8 projection
  and call bookkeeping into the unified store, backfills profile values and recreates only
  indexes used by live queries. A rollback note and `regenerate_legacy_profile_fields()` support
  v8-compatible restoration.

### 6. Connections and consistency

| Setting | Curated library | Student library, state |
|---|---|---|
| Open mode | `file:…?mode=ro&immutable=1` | read-write |
| Journal | (read-only) | `journal_mode=WAL`, `synchronous=NORMAL` |
| Foreign keys | – | `foreign_keys=ON` |
| Busy timeout | – | 5,000 ms |
| Concurrency | Many readers | One writer (the API process), many readers |

`immutable=1` is safe because content updates are applied only while the app is stopped (08 §5).

Copying a database: always the SQLite backup API (`sqlite3.Connection.backup`), never a file copy,
because a WAL database's committed data can sit in the `-wal` file (05 §5).

### 7. Retention

| Data | Kept for | Mechanism |
|---|---|---|
| Sessions and turns | `storage.history_retention_days` (30) since last use, or until "Clear history" | Purge on startup and daily |
| Student memory | Active persistent rows remain until manually removed; temporary events expire in 7 days and inferred rows in 30 days by default | Expiry on startup and in due-memory sweeps |
| Extraction jobs | Retained with attempt and status history for idempotency and daily budgeting | Stale pending jobs are skipped; finished jobs remain as turn anchors |
| Ingest jobs | Last 50 finished | Purge on startup |
| Uploaded PDFs | While their book exists (D-5) | Deleted with the book |
| `uploads\tmp` | Until the next startup | Emptied on startup |
| Turn CSVs | 90 days | Launcher rotation |
| `backend.log` | 5 × 10 MB | Rotating handler |

## 07 · Project structure

> **Status:** Draft v0.1 · **Owner:** Architecture · **Last reviewed:** not yet · **Decisions:** ADR-0010, ADR-0011 (Proposed)

The production tutor is built in a **new repository**. The POC repository stays as it is: the
reference implementation and the record of every measurement this pack cites. Its code is ported
into the new repository module by module, with tests, using the map in §6.

The repository has two halves at the root, **`backend/`** and **`frontend/`**, with the launcher
beside them. Inside `backend/` the code is organised by **component** (tutor, RAG, ingestion, LLM,
speech, storage), not by layer. Replacing a component, or the engine inside one, stays inside that
component's folder.

### 1. Principles

1. **Backend and frontend are separate halves.** `backend/` (Python) and `frontend/` (React) sit
   at the root, each with its own toolchain and lockfile. They meet only at the HTTP contract
   (`docs/architecture/openapi.yaml`). The launcher (`launcher/`, Go) sits beside them and also
   talks to the backend only over HTTP.
2. **The backend is split by component, not by layer.** Each major part of the product (tutor,
   rag, ingestion, llm, speech, storage) has one folder that holds everything about it: its ports,
   its workflow, its engines, its conformance kits and its tests. A change to retrieval is a change
   under `rag/`.
3. **Components meet only at their ports.** A component uses another only through its public
   surface (`from ai_tutor.rag import KnowledgeBase`), never through its modules or its providers.
   A component can be rewritten inside its folder without the others noticing.
4. **Engines are providers.** Everything that talks to an engine (Ollama, sqlite-vec, sherpa-onnx,
   the PDF library, SQLite state) is a folder under its component's `providers/`. Swapping an engine
   means adding a folder and changing the profile ([14](#14--modularity-ports-providers-and-profiles)).
5. **One composition root.** Only `ai_tutor.composition.build()`, called by the API and the tools,
   turns a profile into running services. It is the only code that knows every component.
6. **Configuration is data.** Which provider runs, and with what settings, lives in
   `backend/profiles/`. Prompt wording lives in template files. Changing either one needs no code
   change.
7. **The edges are thin.** `api` turns HTTP into calls on the components. `frontend` draws
   screens. `launcher` starts processes. None of them contains product rules.
8. **No weights, databases or PDFs in git.** They are pinned by URL and SHA-256 and fetched by
   tasks.

### 2. Repository layout

```text
ai-tutor/
├── backend/                                Python 3.12: tutor-api, its components, the PDF library, tools
│   ├── pyproject.toml                      dist: ai-tutor-backend; uv workspace root; extras per engine
│   ├── uv.lock
│   ├── src/ai_tutor/
│   │   ├── api/                            tutor-api: HTTP, SSE, WebSocket; no product rules
│   │   │   ├── main.py                     app factory, lifespan (calls ai_tutor.composition.build)
│   │   │   ├── serve.py                    packaged entry point (uvicorn, 1 worker)
│   │   │   ├── errors.py                   tutor errors → problem+json; the only place error responses are built
│   │   │   ├── sse.py                      SSE encoder, ping, disconnect handling
│   │   │   ├── middleware/                 local_only.py, request_id.py, security_headers.py
│   │   │   ├── routes/
│   │   │   │   ├── v1/                     system.py, sessions.py, turns.py, speech.py, library.py, telemetry.py, dev.py
│   │   │   │   └── internal.py             launcher control routes (12 §7)
│   │   │   ├── schemas/                    HTTP request and response models (Pydantic): the API contract in code
│   │   │   ├── telemetry/                  turn CSVs, prompt log (development only), log viewer server (08 §6)
│   │   │   ├── web.py                      serves the built UI
│   │   │   └── tests/                      route, SSE and contract tests against openapi.yaml, with the test profile
│   │   ├── composition/                    the only code that knows every component
│   │   │   ├── build.py                    build(profile, paths): providers and services, wired
│   │   │   ├── manifests.py                index manifests checked against the profile (14 §8)
│   │   │   └── readiness.py                ReadinessService: every component's health
│   │   ├── tutor/                          COMPONENT · the turn workflow
│   │   │   ├── turns.py                    TurnService: retrieve, build the prompt, stream, record, persist
│   │   │   ├── sessions.py                 SessionService: history window, excerpt reuse
│   │   │   ├── passages.py                 context building: shorten, budget, format the excerpts
│   │   │   ├── prompts.py                  message assembly from a template set
│   │   │   ├── templates/                  template sets as data: poc-v1/{system,context}.txt
│   │   │   └── tests/
│   │   ├── rag/                            COMPONENT · retrieval over the curated and student libraries
│   │   │   ├── ports.py                    KnowledgeBase, VectorIndex, LexicalIndex, Reranker, and their types
│   │   │   ├── providers/
│   │   │   │   ├── composed/               KnowledgeBase (default): embed, search both libraries, merge, cut-off
│   │   │   │   └── sqlite_vec/             VectorIndex: curated and student files, migrations/
│   │   │   ├── testing/                    KnowledgeBaseContract, VectorIndexContract, InMemoryVectorIndex
│   │   │   └── tests/
│   │   ├── ingestion/                      COMPONENT · adding a student's book
│   │   │   ├── ports.py                    DocumentParser
│   │   │   ├── service.py                  IngestionService: intake, duplicate check, hands chunks to rag
│   │   │   ├── jobs.py                     JobQueue, job states, crash recovery
│   │   │   ├── worker.py                   worker process entry point (ADR-0007)
│   │   │   ├── providers/
│   │   │   │   └── textbook_ingest/        DocumentParser over libs/textbook-ingest; error mapping (13 §8)
│   │   │   ├── testing/                    DocumentParserContract, fixture PDFs
│   │   │   └── tests/
│   │   ├── llm/                            COMPONENT · chat and embedding models
│   │   │   ├── ports.py                    ChatModel, EmbeddingModel, ChatCapabilities, UsageReport
│   │   │   ├── providers/
│   │   │   │   ├── ollama/                 both ports over Ollama's HTTP API; runtime service: ollama serve
│   │   │   │   └── openai_compat/          llama-server and other OpenAI-compatible engines (M1, not shipped)
│   │   │   ├── testing/                    kits for both ports, FakeChatModel, FakeEmbeddingModel
│   │   │   └── tests/
│   │   ├── speech/                         COMPONENT · speech to text and text to speech
│   │   │   ├── ports.py                    SpeechToText, TextToSpeech
│   │   │   ├── service.py                  SpeechService: STT streams, synthesis, voice list, thread pool
│   │   │   ├── speech_text.py              rewrites a sentence for speaking (04 §6.2)
│   │   │   ├── providers/
│   │   │   │   └── sherpa/                 Silero VAD + Whisper STT and Piper TTS, all on sherpa-onnx
│   │   │   ├── testing/                    SpeechToTextContract, TextToSpeechContract, FakeSpeech
│   │   │   └── tests/
│   │   ├── storage/                        COMPONENT · sessions, turns and jobs (state.db)
│   │   │   ├── ports.py                    SessionRepository, TurnRepository, JobRepository
│   │   │   ├── providers/
│   │   │   │   └── sqlite/                 state.db, migrations/
│   │   │   ├── testing/                    repository kits, in-memory repositories
│   │   │   └── tests/
│   │   └── common/                         shared kernel · standard library only
│   │       ├── types.py                    types that cross components: BookMeta, Chunk, ParsedBook, Session, Job
│   │       ├── errors.py                   TutorError and every error code (03 §5)
│   │       ├── profile.py                  profile loader (tomllib), placeholders, overrides
│   │       ├── providers.py                ProviderContext and the factory signature (14 §6)
│   │       ├── registry.py                 provider name in the profile → factory, by folder (14 §6)
│   │       ├── governor.py                 ResourceGovernor (02 §6)
│   │       └── telemetry.py                TurnLog, the port the API's CSV writer implements
│   ├── libs/
│   │   └── textbook-ingest/                PDF → clean chunks (13); its own pyproject; knows nothing about the app
│   ├── tools/                              build-machine tools, each its own pyproject; never shipped to laptops
│   │   ├── corpus-builder/                 catalog + profile → library.db + manifest (05 §6)
│   │   ├── evals/                          latency, retrieval, groundedness, STT, ingestion comparison; any profile
│   │   ├── index-migrate/                  copies books between two VectorIndex providers (14 §9)
│   │   └── payload/                        pins + profile → runtime, app and content layers + signed payload.json;
│   │                                       today build_payload.py, the test installer's payload (08 §9.2)
│   ├── profiles/
│   │   ├── reference-8gb.toml              the shipped profile (14 §5)
│   │   ├── dev.toml                        a developer machine: Ollama on 11434, local paths
│   │   └── test.toml                       fakes only; used by CI and end-to-end tests
│   └── tests/                              cross-component integration tests and the offline guard (10 §2–§3)
├── frontend/                               Tutor UI: React 19, Vite, TypeScript
│   ├── package.json
│   ├── pnpm-lock.yaml
│   ├── src/
│   │   ├── app/                            App.tsx, hash router (#/tutor, #/library, #/settings), providers
│   │   ├── api/                            types.gen.ts (generated), http.ts, sse.ts, ws.ts, endpoints/
│   │   ├── features/
│   │   │   ├── tutor/                      TutorPage, ChatBubble, SourceList, useTurn, turnMachine, sentences
│   │   │   ├── voice/                      MicButton, micCapture, pcm16-worklet, useTranscriber, useTts, usePlayer
│   │   │   ├── library/                    LibraryPage, UploadForm, BookCard, JobProgress, useJobEvents
│   │   │   ├── profile/                    GradeSubjectPicker, useProfile
│   │   │   └── system/                     StatusBar, useSystemEvents
│   │   ├── components/                     Button, Banner, Spinner, Dialog
│   │   └── lib/                            telemetry.ts, time.ts, logger.ts
│   ├── public/                             log-viewer.html: the log viewer (08 §6), copied into the build as is
│   └── e2e/                                Playwright flows against the backend with backend/profiles/test.toml
├── launcher/                               AITutor.exe (Go, 12); empty today, the interim launcher is in packaging/installer/
│   ├── go.mod
│   ├── cmd/aitutor/
│   └── internal/                           instance, preflight, update, supervisor, config, browser, tray, logs
├── content/
│   ├── catalog/cbse-2026.yaml
│   ├── eval/                               retrieval/, groundedness/, stt/, latency/ gold sets
│   └── reports/                            ingestion and evaluation reports per corpus version
├── packaging/
│   ├── pins/                               exact versions and hashes of Python, engines and models, per profile;
│   │                                       today runtime.json, content.json (textbook library) and the speech model pins
│   ├── installer/                          Inno Setup installer, interim launcher, icons (test builds, 08 §9)
│   └── dev/                                developer scripts, including the POC's launch.ps1 for comparison runs
├── docs/
│   ├── architecture/                       this pack, its ADRs and openapi.yaml
│   └── experiments/                        measured experiments (EXP-*.md)
├── Taskfile.yml                            one command per job across backend, frontend and launcher
└── .github/workflows/                      ci.yml, nightly.yml, release.yml; today installers.yml (08 §9.2)
```

**Every component has the same shape**, so a reader who knows one knows them all:

```text
<component>/
├── __init__.py          its public surface: re-exports ports.py and the component's services
├── ports.py             the Protocols it owns and the types that cross them
├── service.py           its workflow, when it has one (tutor splits it into turns.py and sessions.py)
├── providers/<engine>/  one folder per engine: the implementation, its migrations or assets, its tests
├── testing/             a conformance kit for each port, and a fake that passes it
└── tests/               tests of the workflow, run against the fakes
```

- Other code imports the component (`from ai_tutor.rag import KnowledgeBase`), never its modules
  or its `providers/`.
- Only providers import engine libraries (`httpx`, `sqlite_vec`, `sherpa_onnx`, `textbook_ingest`).
  Ports and workflows use the standard library only, so the fakes test them with no engine
  installed.
- A provider imports its own component's ports, the public surface of a component below it when it
  needs one (the composed knowledge base uses `ai_tutor.llm.EmbeddingModel`), and `common`. It
  never imports another provider.
- Tests sit inside the folder they test and are left out of the wheel.

Adding an engine adds a folder under one component's `providers/` and, usually, a profile. Nothing
else in the tree changes, except one extra in `backend/pyproject.toml` when the engine needs a new
library.

### 3. Components

| Component | Folder (under `backend/src/ai_tutor/`) | Owns | Providers in v1 | May import |
|---|---|---|---|---|
| **tutor** | `tutor/` | The turn workflow: TurnService, SessionService, context building, prompt templates | – (uses the other components' ports) | `rag`, `llm`, `storage`, `common` |
| **rag** | `rag/` | `KnowledgeBase`, `VectorIndex`, `LexicalIndex`, `Reranker` | `composed` (`KnowledgeBase`), `sqlite_vec` (`VectorIndex`) | `llm`, `common` |
| **ingestion** | `ingestion/` | `DocumentParser`; IngestionService, JobQueue, the worker process | `textbook_ingest` | `rag`, `storage`, `common` |
| **llm** | `llm/` | `ChatModel`, `EmbeddingModel` | `ollama`; `openai_compat` (M1, not shipped) | `common` |
| **speech** | `speech/` | `SpeechToText`, `TextToSpeech`; SpeechService; speech text normalization | `sherpa` | `common` |
| **storage** | `storage/` | `SessionRepository`, `TurnRepository`, `JobRepository` | `sqlite` | `common` |

Around the components:

| Part | Folder | Role | May import |
|---|---|---|---|
| api | `api/` | HTTP, SSE and WebSocket; no product rules | `composition`; the public surface of `tutor`, `ingestion` and `speech`; `common`; FastAPI, uvicorn, Pydantic |
| composition | `composition/` | `build()`, readiness, index manifest checks | Every component's public surface and `common`. Providers only by name, through the registry. |
| common | `common/` | Types and errors that cross components, profile loader, provider registry, governor | Python standard library only |

**Replacing a component.** Other folders see a component only through its ports, so every change
comes in one of three sizes, and none of them leaves the component's folder:

| Change | Example | What you touch |
|---|---|---|
| Swap an engine | sqlite-vec → LanceDB; Ollama → `llama-server` | A new folder in `rag/providers/` or `llm/providers/`, a profile line, pins |
| Swap the approach inside a component | A RAG library that does its own indexing and search | A new `rag/providers/<approach>/` that implements `KnowledgeBase` whole; `knowledge_base.provider` in the profile |
| Rewrite the component | A new retrieval design | Everything under `rag/` except `ports.py`, which `tutor` and `ingestion` depend on. The kits in `rag/testing/` prove the rewrite is a drop-in. |

`tutor`, `ingestion`, `api`, `frontend` and `launcher` do not change in any of these rows. Changing
a port is different: it changes the contract between components, so it needs two providers that
need it (§7) and updates every caller in the same pull request. 14 §9 has the playbook for each
kind of swap.

**Packages and dependencies**

| Path | Distribution | Depends on | Must not depend on |
|---|---|---|---|
| `backend/` (`src/ai_tutor`) | `ai-tutor-backend` | `fastapi`, `uvicorn`, `pydantic`, `python-multipart` (used only by `api`). One extra per engine library: `ollama` (`httpx`), `sqlite-vec` (`sqlite-vec`), `sherpa` (`sherpa-onnx`, `numpy`), `textbook-ingest` (`textbook-ingest[pdf]`) | – |
| `backend/libs/textbook-ingest` | `textbook-ingest` | `pypdf` (optional extra) | `ai_tutor` or any app code |
| `backend/tools/*` | `ai-tutor-tools-*` | `ai-tutor-backend` (its composition root), with the extras a profile names | `ai_tutor.api` |
| `frontend/` | npm package | React, Vite | – (talks to the API over HTTP only) |
| `launcher/` | Go module | Go standard library, `x/sys`, `go-winio`, `systray`, `lumberjack` | – (talks to the backend over HTTP only) |

The payload installs `ai-tutor-backend` with only the extras its profile names, so the library of
an engine the profile does not use is never shipped.

### 4. Dependency rules (enforced)

```mermaid
flowchart TB
  frontend["frontend"] -- "HTTP /api/v1" --> api
  launcher["launcher"] -- "starts; /health, /internal" --> api
  launcher -. "reads payload.json" .-> payload["backend/tools/payload"]
  tools["backend/tools/*"] --> composition
  subgraph backend["backend/src/ai_tutor · every box may also import common"]
    api["api"] --> composition["composition<br/>wires every component,<br/>loads providers by name"]
    api --> tutor["tutor"]
    api --> ingestion["ingestion"]
    api --> speech["speech"]
    tutor --> rag["rag"]
    tutor --> llm["llm"]
    tutor --> storage["storage"]
    ingestion --> rag
    ingestion --> storage
    rag --> llm
  end
  ingestion -. "textbook_ingest provider" .-> ti["backend/libs/textbook-ingest"]
```

`backend/pyproject.toml` declares import-linter contracts, and CI fails on any violation:

```toml
[tool.importlinter]
root_packages = ["ai_tutor", "textbook_ingest"]

[[tool.importlinter.contracts]]
name = "Components depend downwards only; siblings are independent"
type = "layers"
layers = [
  "ai_tutor.api",
  "ai_tutor.composition",
  "ai_tutor.tutor | ai_tutor.ingestion",
  "ai_tutor.rag | ai_tutor.speech",
  "ai_tutor.llm | ai_tutor.storage",
  "ai_tutor.common",
]

[[tool.importlinter.contracts]]
name = "Only the registry reaches providers"
type = "forbidden"
source_modules = ["ai_tutor.api", "ai_tutor.composition", "ai_tutor.tutor", "ai_tutor.common"]
forbidden_modules = ["ai_tutor.llm.providers", "ai_tutor.rag.providers", "ai_tutor.ingestion.providers",
                     "ai_tutor.speech.providers", "ai_tutor.storage.providers", "textbook_ingest"]

[[tool.importlinter.contracts]]
name = "Providers are independent of each other"
type = "independence"
modules = ["ai_tutor.llm.providers.ollama", "ai_tutor.llm.providers.openai_compat",
           "ai_tutor.rag.providers.composed", "ai_tutor.rag.providers.sqlite_vec",
           "ai_tutor.ingestion.providers.textbook_ingest", "ai_tutor.speech.providers.sherpa",
           "ai_tutor.storage.providers.sqlite"]
```

The full file adds two more contracts per component. One keeps its ports and workflow off every
`providers` package, its own included. The other keeps engine libraries inside `providers/`. A new
provider adds its module to the independence list in the same pull request.

### 5. Tooling

| Concern | Choice | Notes |
|---|---|---|
| Python workspace | **uv** workspace in `backend/`, Python 3.12, one `uv.lock` | Members: the backend itself, `libs/textbook-ingest` and `tools/*`. `uv sync --all-extras` installs everything in editable mode for development. |
| Web | **pnpm**, Vite, TypeScript strict | `frontend/` |
| Launcher | **Go** module | `launcher/`; cross-compiled for Windows from Linux CI |
| Task runner | **Taskfile** (go-task) at the root | One command per job on every OS: `task setup`, `task dev`, `task test`, `task lint`, `task evals PROFILE=…`, `task corpus PROFILE=…`, `task payload PROFILE=…` |
| Lint and types | ruff, mypy (strict on `ai_tutor`), import-linter; oxlint and `tsc`; `gofmt`, `go vet`, `staticcheck` | All in pre-commit and CI |
| Tests | pytest (+ the conformance kits), Vitest, Playwright, `go test` | 10 |
| CI | GitHub Actions with path filters | A change inside one component runs that component's tests and kits, the tests of the components that import it, and the end-to-end suite. A change under `frontend/` or `launcher/` runs only that half and the end-to-end suite. |
| Versions | `ai-tutor-backend`, `textbook-ingest`, the frontend and the launcher each have a semantic version; release-please (manifest mode) writes their changelogs | The payload records the exact version of each, and the profile it was built with |

A developer's first hour:

```bash
task setup                    # uv sync --all-extras, pnpm install, go mod download, fetch pinned dev models
task dev                      # tutor-api with backend/profiles/dev.toml + Vite dev server
task test                     # components, kits with fakes, api, frontend, launcher
task evals PROFILE=dev        # the 20-question latency set against your local engines
```

**Adding a provider, step by step:**

1. Create `backend/src/ai_tutor/<component>/providers/<engine>/` with an `__init__.py` that
   exports a factory for each port it implements (`create_vector_index`, 14 §6), and a `tests/`
   folder.
2. Implement the port from the component's `ports.py`. Translate the engine's errors into the
   errors in `common/errors.py` and its timings into the port's reports.
3. If the engine needs a library, add an extra named after the provider in `backend/pyproject.toml`.
   Add `runtime_services()` if the engine needs its own process (14 §7).
4. Subclass the port's conformance kit from `ai_tutor.<component>.testing` in
   `tests/test_contract.py` and make it pass.
5. Add the provider's module to the import-linter independence list (§4).
6. Add or change a profile, and pin any binaries or weights.
7. Run the evaluations the swap table in 14 §9 names for this kind of change.
8. Add the licence row to 09 §5.

**Adding a component** is rare: a new capability, such as quizzes after v1. It is a new folder
with the shape in §2, a place in the layers contract (§4), its services wired in
`composition/build.py`, and routes in `api/` if the UI needs them.

### 6. Where the POC's code goes

Paths starting `ai_tutor/` are under `backend/src/`.

| POC (this repository) | New repository |
|---|---|
| `apps/backend/app/routers/*.py` | `ai_tutor/api/routes/v1/*.py` (HTTP only); the logic moves to the components (`tutor/`, `ingestion/`, `speech/`) |
| `app/schemas.py` | `ai_tutor/api/schemas/` (HTTP models) and `ai_tutor/common/types.py` (types that cross components) |
| `app/config.py` | `backend/profiles/*.toml` (provider choice and tuning) and the API's process settings (bind address, paths, packaged flag) |
| `app/guards.py` | `ai_tutor/api/middleware/local_only.py` |
| `app/services/ollama_client.py`, `rag/embeddings.py` | `ai_tutor/llm/providers/ollama/` |
| `app/services/rag/store.py` | `ai_tutor/rag/providers/sqlite_vec/` |
| `app/services/rag/retrieval.py` | `ai_tutor/rag/providers/composed/` (search, merge, cut-off) and `ai_tutor/tutor/passages.py` (shorten, budget, format) |
| `app/services/rag/followup.py` | Not carried over (05 §2) |
| `app/services/rag/ingest.py` | `ai_tutor/ingestion/` (service, jobs, worker) and `ai_tutor/ingestion/providers/textbook_ingest/` |
| `app/services/rag/pdf_text.py`, `chunking.py`, `quality.py` | **Not ported.** `textbook-ingest` replaced them. |
| `app/services/tutor.py` (chat prompt) | `ai_tutor/tutor/templates/poc-v1/` (wording) and `ai_tutor/tutor/prompts.py` (assembly) |
| `app/services/tutor.py` (quiz, explain) and `routers/tutor.py` | Parked; not ported for v1 |
| `app/services/sessions.py` | `ai_tutor/tutor/sessions.py` and `ai_tutor/storage/providers/sqlite/` |
| `app/services/turnlog.py`, `promptlog.py` | `ai_tutor/api/telemetry/` |
| `app/services/groundedness.py`, `scripts/eval/*` | `backend/tools/evals/`, `backend/tools/corpus-builder/` |
| `apps/backend/tests/*` | Split by component: rule and workflow cases to each component's `tests/`, store and retrieval cases to the providers' `tests/` |
| `libs/textbook-ingest` | `backend/libs/textbook-ingest`, moved as is with its 79 tests |
| `stt.py`, `tts.py` on branch `aibharat-stt` | `ai_tutor/speech/providers/sherpa/` |
| `apps/frontend` | `frontend/`, reorganised into feature folders; browser speech libraries dropped |
| `packaging/build_payload.py`, `pins*.json` | `backend/tools/payload`, `packaging/pins/` |
| `packaging/windows/launch.ps1`, `AITutor.cmd` | `launcher/` (AITutor.exe); the script is kept in `packaging/dev/` |
| `installer/` | `packaging/installer/` |
| `docs/groundedness/`, `docs/experiments/` | `content/eval/` (gold sets) and `docs/experiments/` (write-ups) |

### 7. Conventions

| Area | Rule |
|---|---|
| Python style | ruff (lint and format), line length 100, type hints everywhere, mypy strict on `ai_tutor` |
| Python tests | pytest with `pytest-asyncio`. Component tests use the fakes. Provider tests run the conformance kit. Tests that need real engines are marked `@pytest.mark.slow` and run nightly on the reference laptop. |
| TypeScript | `strict: true`, oxlint, no `any` in `api/` or `features/` |
| UI tests | Vitest for logic (`sentences`, `turnMachine`, `sse`); Playwright end to end (`frontend/e2e/`) against the backend with `backend/profiles/test.toml` |
| Go | `gofmt`, `go vet`, `staticcheck`, `go test ./...`; no cgo |
| Comments | Explain why, with the measurement when there is one, as the POC already does |
| Branches | Short-lived feature branches, pull requests into `main`, CI green before merge |
| Dependencies | Pinned. A new dependency needs a line in the PR on why, its licence and its payload size. |
| Components | New code goes in the component whose capability it serves. Code that two components need goes in `common` only if it is a type or an error; shared behaviour belongs behind a port. |
| Configuration | New tuning goes in the profile section of the provider or policy it belongs to, with a default and a validation rule. New process settings go in the API's settings and 02 §8. |
| Errors | New errors go in `ai_tutor/common/errors.py` and in 03 §5 in the same PR |
| API changes | `openapi.yaml` first, then code; the contract test fails otherwise (10 §4) |
| Ports | A port changes only when two providers need the change. Its conformance kit and every caller change in the same PR. |

## 08 · Deployment and operations

> **Status:** Draft v0.1 · **Owner:** Packaging · **Last reviewed:** not yet

§1–§8 are the production target. What test builds install today, and where that differs from
the target, is in [§9](#9-test-builds-the-windows-installer-as-built).

### 1. Deployment view

```mermaid
flowchart TB
  subgraph pf["Program Files/AITutor · immutable · admin to change"]
    py["runtime/python<br/>CPython 3.12 + wheels<br/>(fastapi, sqlite-vec, sherpa-onnx, …)"]
    ol["runtime/ollama<br/>ollama.exe + CPU runners"]
    mo["runtime/models/ollama<br/>chat + embedding blobs"]
    ms["runtime/models/speech<br/>VAD · STT · TTS voice"]
    bin["bin<br/>AITutor.exe · uninstall"]
    cfg["config/device.json"]
  end
  subgraph pd["ProgramData/AITutor · mutable · Users=Modify"]
    app["app/current → app/1.4.2<br/>python packages · web · profiles"]
    con["content/current → content/cbse-2026.1<br/>library.db · manifest.json"]
    st["state<br/>state.db · user-library.db · uploads · ollama home"]
    lg["logs"]
    ib["inbox<br/>update packages"]
  end
  subgraph procs["Processes · loopback only"]
    p1["AITutor.exe<br/>tray · Job Object"]
    p2["ollama serve :11435"]
    p3["python -m ai_tutor.api.serve :8756"]
    p4["chrome/msedge --app"]
    p5["ingest worker<br/>(only while adding a book)"]
  end
  bin --> p1
  p1 --> p2
  p1 --> p3
  p1 --> p4
  p3 --> p5
  ol --> p2
  mo --> p2
  py --> p3
  ms --> p3
  app --> p3
  con --> p3
  st --> p3
  p1 --> ib
```

Why two roots: executables live in Program Files because AppLocker's default rules allow running
programs from there and block ProgramData, and school antivirus flags binaries started from
ProgramData. Everything an update must rewrite lives in ProgramData, with `Users=Modify` granted
once by the elevated install, so updates apply without admin rights. (`packaging/README.md` has
the full reasoning.)

### 2. Install layout

```text
C:\Program Files\AITutor\                 Administrators=F, Users=RX
├── runtime\python\                       vendored CPython 3.12 + Windows wheels
├── runtime\ollama\                       ollama.exe + CPU ggml runners (no CUDA, no Vulkan)
├── runtime\models\ollama\                chat model and embedding model blobs
├── runtime\models\speech\
│   ├── vad\silero_vad.onnx
│   ├── stt\whisper-base.en-int8\         encoder, decoder, tokens
│   └── tts\en_IN-indian_accent_60\       model.onnx, model.json, espeak-ng-data\
├── runtime\payload.json                  signed manifest: versions, model tags, file hashes (12 §5)
├── bin\                                  AITutor.exe (launcher, signed), uninstall.ps1, icon
└── config\                               device.json (site, channel, update key); site.json (optional, allow-listed tuning)

C:\ProgramData\AITutor\                   inheritance broken, explicit ACEs
├── app\<version>\, app\current           python\ (ai-tutor-backend, textbook-ingest), web\, profiles\
├── content\<version>\, content\current   library.db, manifest.json
├── state\                                state.db, user-library.db, uploads\, ollama\ (OLLAMA home)
├── logs\
└── inbox\                                drop zone for update packages
```

Changes from today's layout: speech models move from the web folder (where the POC's browser
voice lived) to `runtime\models\speech`; `state\` gains `state.db`, `user-library.db` and
`uploads\`; app and content get versioned folders so an update can be rolled back; and the app layer
holds the installed backend package (every component and its providers), `textbook-ingest` and the
profiles, instead of a single `backend\app` folder.

### 3. Processes and ports

| Process | Listens on | Started by | Priority | Notes |
|---|---|---|---|---|
| `AITutor.exe` | – | Desktop shortcut | Normal | Tray icon. Holds `Global\AITutor.Launcher`; a second click hands off to it. Owns the Job Object every other process below runs in (12). |
| `ollama.exe serve` (+ `llama-server` children) | 127.0.0.1:11435 | Launcher | Normal | Not 11434, so it never collides with a separately installed Ollama |
| `python.exe -m ai_tutor.api.serve` | 127.0.0.1:8756 | Launcher | Normal | One uvicorn worker (02 §6) |
| `python.exe` ingest worker | – | tutor-api | Below normal | Exists only while a book is being added |
| `chrome.exe` or `msedge.exe` | – | Launcher | Normal | `--app=http://127.0.0.1:8756/`, profile "AI Tutor", extensions disabled |

Nothing listens on any interface except loopback.

### 4. Lifecycle

**Start.** The launcher applies any pending update (§5), starts Ollama and waits for
`/api/version`, starts the backend and waits for `/health`, then opens the window. The UI then
waits for `/api/v1/ready` (02 §7). Chrome is preferred, then Edge. If neither is found, the
default browser opens as a normal tab and the launcher logs it. The full behaviour, including
single instance, pre-flight checks, timeouts and the tray, is in [12](#12--launcher-and-process-supervisor).

With speech in the backend (ADR-0002), Edge is a full fallback: the app no longer depends on
Chrome's on-device speech recognizer or its language pack.

**Close.** Closing the window leaves the backend and Ollama running, so reopening is instant (the
POC's design). That keeps about 2.2–3.4 GiB resident (01 §5.2), which slows any other program the
student opens. v1 adds an **idle shutdown**: if no request arrives for `IDLE_SHUTDOWN_MINUTES`
(default 30) and no window is open, the launcher stops the stack gracefully (12 §4). The next start
pays the cold load (about 6 s for the chat model).

**Crash.** The launcher restarts a crashed backend or Ollama once. A second crash within 5 minutes
stops the stack, shows the problem in the tray, and offers "Collect logs for support" (12 §4).
Every process runs in the launcher's Job Object, so nothing keeps running if the launcher itself
dies.

### 5. Updates

| Layer | Contents | Size | Changes | Applied by |
|---|---|---|---|---|
| runtime | Python, engine binaries (Ollama today), model weights, speech models | ~1.4 GB plus models | Rarely (a model or engine change) | Full installer (MSI), needs admin |
| app | The backend package (every component and its providers) and `textbook-ingest`, built UI, profiles | 156 KB packed today (measured); a little more with the components and providers | Weekly or monthly | Launcher, from the inbox, no admin |
| content | Curated `library.db` + manifest | 5.6 MB packed today, ~100 MB for both CBSE phases | Per curriculum change | Launcher, from the inbox, no admin |

A swap that only changes Python code or a profile (a new retrieval strategy, a pure-Python
provider) ships as an app update. A swap that brings a new engine binary or new weights also needs
a runtime update (14 §9).

```mermaid
flowchart LR
  drop["Package copied to inbox<br/>(USB, LAN share, later a hub)"] --> verify{"Signature and SHA-256<br/>match the manifest?"}
  verify -- no --> rej["Move to inbox/rejected<br/>log the reason"]
  verify -- yes --> compat{"Compatible?<br/>app ↔ content schema range,<br/>runtime version"}
  compat -- no --> hold["Keep in inbox<br/>log what it needs"]
  compat -- yes --> extract["Extract to app/VERSION<br/>or content/VERSION"]
  extract --> switch["Point current at the new version<br/>keep the previous one"]
  switch --> start["Start the app"]
  start --> health{"Ready within 120 s?"}
  health -- yes --> done["Delete versions older than previous"]
  health -- no --> back["Point current back<br/>restart, log the failure"]
```

Rules:

- Updates apply **only while the app is stopped**, at the next launch, run by `AITutor.exe` before
  it starts the backend (12 §4). That is what makes it safe to open the curated library as
  immutable (06 §6).
- Every package carries a manifest with its version, the versions it requires, and the SHA-256 of
  every file, signed with the project's Ed25519 key. The public key ships in `device.json`.
  Unsigned packages are rejected (09 §3).
- A content package says which library schema versions it uses. An app package says which ones it
  reads. The launcher refuses a combination that would leave the library unreadable.
- The student library and `state.db` are never touched by app or content updates, only by the
  backend's own migrations (06 §5).

### 6. Logs and diagnostics

| File | Written by | Content | Rotation |
|---|---|---|---|
| `logs\launcher.log` | AITutor.exe | JSON lines: start, stop, update steps, restarts, browser choice | 5 × 5 MB |
| `logs\backend.log` | tutor-api | JSON lines, with request and turn ids | 5 × 10 MB |
| `logs\ollama.log` | Ollama, captured through a pipe by the launcher | Model loads, memory, CPU features, per-request timing lines | 5 × 10 MB |
| `logs\backend.stdio.log` | The backend's console output, captured by the launcher | Errors from before logging is set up | 5 × 5 MB |
| `logs\turns-backend.csv` | tutor-api | Per-turn timings and sizes, no text | 90 days |
| `logs\turns-frontend.csv` | tutor-api, from the UI | UI-side timings, no text | 90 days |

What the backend's files contain, and the rules that keep student text out of them, are in 15.

**Collect logs for support** in the tray menu (or `AITutor.exe --collect-logs`) zips `logs\`,
`config\`, the installed versions, and machine
facts (CPU, RAM total and free, Windows build, browser versions) into one file on the desktop for
support. It never includes `state.db`, `user-library.db` or uploads, because those hold the
student's questions and books.

**Log viewer.** `app\current\web\log-viewer.html` (source: `frontend/public/log-viewer.html`)
shows a logs folder in the browser: the latency numbers against the targets in 01 §5.1, each
turn's stages, warnings and errors, and the runs compared. In development it also shows
`prompts.jsonl`. It is one HTML file with no dependencies. Its content security policy allows
no connection except to the address the page came from, and it works with the backend stopped.
It reads `backend.log`, `launcher.log`, both turn CSVs and `prompts.jsonl`, including rotated and
set-aside copies. `ollama.log` and `backend.stdio.log` are shown as plain text.

There are two ways to open it:

- **With the logs already loaded.** `python -m ai_tutor.api.telemetry.viewer` serves the page
  and the log directory, read-only, on 127.0.0.1, then opens the browser. The directory is
  `AITUTOR_LOG_DIR`, else `backend/logs` in a checkout, else `C:\ProgramData\AITutor\logs`. The
  page then follows the files live. The command uses only the standard library, so on a laptop it
  runs on the bundled Python: test builds add the Start-menu shortcut **AI Tutor (test build)
  Logs** for it (§9.5), and a later `AITutor.exe --logs` may replace that. It refuses requests whose Host is not its own, so a website cannot reach
  the logs through DNS rebinding.
- **From disk.** A page opened from disk may read a folder only after someone picks it, so the
  viewer asks for one. This is the way to read a support bundle unzipped on another machine.
  Chrome can remember the folder, so later visits may open it without asking.

### 7. Troubleshooting

| Symptom | Look at | Likely cause and fix |
|---|---|---|
| Window never opens | Tray icon status, `launcher.log` | The tray says why: another program holds port 8756 or 11435, files are missing, or Ollama did not start. |
| "The tutor model isn't available" | `ollama.log`, `/api/v1/ready` | Models folder missing or corrupt; reinstall the runtime layer. |
| First answer takes 15 s or more | `turns-backend.csv` `load_ms` | The model was not resident (cold start or reloaded under memory pressure). Check free RAM; close other programs. |
| Every answer is slow | `turns-backend.csv` `prefill_ms` / `prompt_tokens` | About 10 ms per token is normal on the reference laptop (23 Sep). Well above that, say 20, means the CPU is throttled or busy. Check power mode (plugged in, best performance) and background scans. |
| Mic button disabled | `/api/v1/ready` `stt` | STT model missing, or Windows microphone privacy blocks the browser. |
| No sound | `/api/v1/ready` `tts`, Windows volume | Voice model missing, or audio not yet unlocked by a tap. |
| A book stays at "Adding…" | Job in the Library page, `backend.log` | Interrupted (`INGEST_INTERRUPTED`): retry. Unreadable PDF: see the hint. |
| Answers say "not in your textbooks" for everything | `/api/v1/ready` `library` | Library missing or built with a different embedding model (`EMBEDDING_MODEL_MISMATCH`). |

### 8. Supported hardware

| | Reference (all measurements) | Proposed minimum (D-6) |
|---|---|---|
| CPU | Intel i5-1145G7, 4 cores / 8 threads, AVX-512 | 4 physical cores with AVX2 |
| RAM | 8 GB | 8 GB. 4 GB laptops are not supported: the models alone exceed the memory |
| Free disk | – | 8 GB: ~3.5 GB installed, room for one previous app and content version, student books |
| OS | Windows 11 | Windows 10 22H2 or Windows 11, 64-bit |
| Browser | Chrome | Edge (preinstalled) or Chrome |
| Microphone and speakers | Built-in | Built-in or a headset. A headset helps in noisy classrooms. |

The fleet includes 15 W dual-core laptops at the low end (`store.py` docstring). They are below the
proposed minimum; whether to support them with a smaller model is decision D-6.

### 9. Test builds: the Windows installer as built

> **As built**, as of 27 Oct 2026. §1–§8 describe the production target. This section describes
> what the test installer puts on a laptop today, for internal testing on the reference laptop:
> since 27 Oct 2026 it installs per user without administrator rights, and the models download on
> the first start instead of shipping inside it. §9.9 lists where it differs from the target. The
> tester's guide is `packaging/installer/README.md`.

#### 9.1 The pieces

| Piece | Where | Job |
|---|---|---|
| Pins | `packaging/pins/runtime.json` (Python, the VC++ runtime's minimum version, Ollama, chat model, E5, Inno Setup), `content.json` (textbook library), `stt-canary-model.json`, `tts-model.json`; `backend/uv.lock`; `frontend/pnpm-lock.yaml` | The size and SHA-256 of every file the build downloads or the laptop downloads. A mismatch stops the build, or the laptop's download. |
| Payload build | `backend/tools/payload/build_payload.py` | Downloads, checks and lays out the program in `build/payload`, and writes `config\models.json`, the list of models the laptop downloads. Runs on macOS, Linux or Windows. |
| Installer | `packaging/installer/AITutor.iss`, Inno Setup 6.6 or later (CI pins 6.7.3) | Compiled twice from one payload: **online** and **lite** (§9.3). One screen, then install. Runs as the signed-in user, never elevated, and carries no models. |
| Interim launcher | `packaging/installer/launcher/aitutor_launcher.py` | Runs on the bundled `pythonw.exe`, standard library only. Downloads whatever models are missing, starts Ollama and tutor-api, opens the window, and stops everything when the window closes. Stands in for `AITutor.exe` (12). |
| Model downloader | `packaging/installer/launcher/aitutor_models.py` | The launcher's first-start download: resumable, every file checked against its pinned SHA-256 (§9.7). Tested by `packaging/installer/tests/`. |
| CI | `.github/workflows/installers.yml` | Tests the downloader, then builds both Windows variants on a `windows-latest` runner, and the Apple-silicon and Intel Mac `.pkg` on Mac runners (`packaging/macos`), when a tag `installer-*` is pushed. |

#### 9.2 Building the payload and the installers

```mermaid
flowchart LR
  trigger["Push a tag installer-*<br/>or run from the Actions tab"] --> test
  subgraph ci["installers.yml, windows job · windows-latest runner"]
    test["pytest packaging/installer/tests<br/>the model downloader"] --> restore
    restore["Restore the cache<br/>downloads<br/>keyed by packaging/pins/*.json"] --> build
    build["build_payload.py<br/>python → crt → ollama → packages → web<br/>→ models → library → app → manifest"] --> payload[("build/payload<br/>config/build.json · config/models.json")]
    payload --> save["Save the cache<br/>before the compile"]
    save --> inno["Install Inno Setup 6.7.3<br/>SHA-256 checked"]
    inno --> iscc["ISCC AITutor.iss<br/>once per variant"]
  end
  pins["packaging/pins/*.json<br/>backend/uv.lock · frontend/pnpm-lock.yaml"] -. "every download checked" .-> build
  up["python-build-standalone · Ollama release<br/>Python package index"] --> build
  vs["Visual Studio on the runner<br/>VC++ runtime DLLs, found with vswhere"] --> build
  hosts["registry.ollama.ai · Hugging Face · GitHub<br/>the models' hosts"] -. "chat model manifest;<br/>one byte of each model file" .-> build
  rel["GitHub release library-2026-10-15<br/>gh with GH_TOKEN"] --> build
  iscc -- "online" --> oa["Artifact AITutor-Setup-tag-online<br/>one .exe"]
  iscc -- "/DLite" --> la["Artifact AITutor-Setup-tag-lite<br/>one .exe"]
```

The payload build runs these steps in order; `--only` and `--skip` take their names.

| Step | Puts in `build/payload` | Checks, and why |
|---|---|---|
| `python` | `python\`: CPython 3.12.15 for Windows from python-build-standalone (`install_only_stripped`) | Pinned digest. Not PyInstaller: nothing unpacks itself into a temp folder, which school antivirus watches. |
| `crt` | The Visual C++ runtime DLLs (`msvcp140*.dll`, `vcruntime140*.dll`, `concrt140.dll`) beside `python.exe`, from Visual Studio's redistributable `Microsoft.VC14x.CRT` folder; `config\vc-crt.json` | At least the pinned version (14.44). ONNX Runtime and pymupdf need `msvcp140.dll`, which a fresh Windows lacks, and Setup has no admin rights to run vc_redist. Windows looks for a `.pyd`'s DLLs in `python.exe`'s folder first, so the app-local copy is the one used. Found with `vswhere` on Windows; elsewhere `--crt-dir`. |
| `ollama` | `ollama\`: Ollama 0.40.0 for Windows, CPU runners only | Pinned digest. The CUDA and Vulkan runners are dropped (1.8 GB), so a GPU runner can never be picked. `llama-server.exe` and the ggml DLLs must stay. |
| `packages` | Every runtime wheel `uv.lock` pins for Windows and Python 3.12 (extras `ollama`, `speech-piper`), and the backend's own wheel, built from the files Git tracks, all in `python\Lib\site-packages` | No `.so` or `.dylib` files; `sqlite_vec\vec0.dll` present; no PyTorch packages in the runtime. |
| `web` | `web\`: `pnpm build` of `frontend/` | `index.html` exists. |
| `models` | No models: `config\models.json`, what the laptop downloads on its first start (§9.7), and `config\models.ini`, its sizes for Setup. Four groups, smallest first: the Piper voice, Canary with its `model-manifest.json`, E5, and the chat model as an Ollama store (every blob, and the manifest, which is fetched here, checked against its pinned digest and shipped in `models.json`) | Each file's address, size and SHA-256 come from the pins. The build asks every address for its first byte: the host must answer `206` and report the pinned size, so a laptop never meets a file it cannot fetch or resume. |
| `library` | `library\user-library.db` and `library.ini` (§9.6) | The zip and the database inside it against `content.json`; the library's `meta.embedding_model` is the E5 the laptop downloads, or the tutor would refuse it. |
| `app` | `profiles\reference-8gb.toml`, `launcher\`, `config\build.json` (version, commit, what went in), `config\expected-files.json` | The profile and `runtime.json` name the same chat model. `AITutor.iss` names the pinned E5 files. |
| `manifest` | Prunes build-only files (headers, link libraries and IDLE), and the `models\` and `redist\` an older build left in a reused folder; compiles every `.py` to `.pyc` with `--invalidation-mode unchecked-hash`; writes `config\manifest.json` (SHA-256 of every file), and the installed size and the models' size into `build.json` | Every expected file is present. The launcher tells Python never to write `.pyc` files in the app folder, so they ship precompiled. |

The CI cache is keyed by the hash of `packaging/pins/*.json` and is saved before the compile, so
a failed compile keeps the ~1.5 GB of downloads. Both variants are compiled from the one payload:
lite with `/DLite` and an installed size that leaves out `ollama\`. Each variant is one `.exe`,
its own artifact, kept 14 days. Built by hand, the payload needs uv, pnpm, `gh` (signed in) and
the network, and the compile needs Windows (`packaging/installer/README.md`).

#### 9.3 Online and lite

| | Online | Lite |
|---|---|---|
| File | `AITutor-Setup-<version>-<commit>.exe` | `AITutor-Setup-<version>-<commit>-lite.exe` |
| First start downloads | About 2.5 GB: chat model, E5, speech models | About 0.7 GB: speech models, and E5 unless Setup copied one in |
| Ollama and chat model | Its own Ollama in the program folder; the chat model downloaded into the data folder | The laptop's: by default the POC's `C:\Program Files\AITutor\runtime\ollama\ollama.exe` and `runtime\models\ollama`, or browsed to at install. Setup remembers them for the next install. Never downloaded. |
| E5 | Downloaded | Optional at install: copied from a folder the tester picks (by default this user's earlier install, or an earlier per-machine test build's) when it is the pinned model's size; downloaded otherwise. The first start checks a copied E5's SHA-256 and keeps it. |
| Extra first page | – | "Use what is already on this laptop": each path with a ✓ or a "!" and a Browse button, and E5 marked as downloading when none is found. Setup will not go on while the Ollama paths are wrong. |
| Silent install | `/SITEID=`, `/LIBRARY=replace`, `/DOWNLOADMODELS=yes` | The same, plus `/OLLAMAEXE=`, `/OLLAMAMODELS=`, `/E5DIR=` |
| Everything else | Python, UI, launcher, textbook library | The same |

An Ollama must be used with the model folder it wrote itself: a newer Ollama tries to upgrade an
older one's folder and fails on a read-only one. Lite refuses an Ollama or model folder inside the
test build's own folder, because Setup replaces that folder. Both variants share one `AppId`, so
installing one over the other replaces it. It is not the earlier, per-machine test builds'
`AppId`: an administrator installed those, and a student can neither replace nor remove them.

#### 9.4 What Setup does

```mermaid
flowchart TD
  run(["Run AITutor-Setup-….exe<br/>as the signed-in user, no administrator prompt"]) --> variant{"Lite?"}
  variant -- yes --> paths["Page: use what is already on this laptop<br/>ollama.exe · its model folder · e5-small (optional)<br/>found, or Browse"]
  paths --> pathsok{"Ollama and its<br/>model folder usable?"}
  pathsok -- no --> paths
  pathsok -- yes --> page
  variant -- no --> page["Page: Install AI Tutor<br/>64-bit Windows · memory · free disk with the models<br/>textbook library · the first start's download · school or site ID"]
  page --> pageok{"Enough disk, valid site ID,<br/>8 GB or confirmed?"}
  pageok -- no --> page
  pageok -- yes --> clear["Delete the old build's program folders<br/>and, when the library is replaced,<br/>its -wal and -shm files"]
  clear --> copy["Copy the program to LOCALAPPDATA\Programs<br/>and the library to LOCALAPPDATA\AITutor-Test\data,<br/>when it goes in"]
  copy --> e5["Lite: copy E5<br/>from the chosen folder, if usable"]
  e5 --> cfg["Write config/device.json<br/>and config/launcher.json"]
  cfg --> check["aitutor_launcher.py --check"]
  check -- fails --> warn["Message: send launcher.log to support<br/>the app is not started · exit code 9"]
  check -- passes --> silent{"Silent?"}
  silent -- no --> open(["Open the AI Tutor:<br/>its first start downloads the models"])
  silent -- "yes, /DOWNLOADMODELS=yes" --> bg(["Start --download-models<br/>in the background · exit code 0"])
  silent -- yes --> done(["Exit code 0"])
```

| Step | Rule |
|---|---|
| Privileges | `PrivilegesRequired=lowest`, with no override: Setup never asks for administrator rights, and writes nothing to Program Files, ProgramData or HKLM. Its uninstall entry is the user's. |
| Folder | Always `%LOCALAPPDATA%\Programs\AITutor-Test`, with no folder page. Windows 10 1809 or later, 64-bit. |
| Laptop check | Under 7,400 MB of memory (an "8 GB" laptop shows Windows about 7.7 GB), Setup asks "Install anyway?". Less free disk, on the drive of `%LOCALAPPDATA%`, than the program, the first start's download and 1 GB together, and it refuses. |
| Site ID | Optional, letters, digits, `-` and `_`, up to 40 characters, remembered for the next install. Written to `config\device.json`; nothing reads it yet. |
| Upgrade | `python\`, `ollama\`, `web\`, `profiles\` and `launcher\` are deleted before the copy, so no file of an older build lingers. The data folder, with the downloaded models, is never touched; a model the new build pins differently downloads on its first start. |
| VC++ runtime | Nothing to install: the payload carries the DLLs beside `python.exe` (§9.2, `crt`). |
| `launcher.json` | The install's name, the data folder, which `ollama.exe` and model folder to use, and `chat_model`: `download` (online, the data folder's `models\ollama`) or `external` (lite's choices, never downloaded). |
| Install check | `aitutor_launcher.py --check`: every file in `expected-files.json` exists; the bundled Python loads sqlite-vec and imports tokenizers, sherpa-onnx, onnxruntime, piper, pymupdf, fastapi, uvicorn and the app; `ollama.exe --version` runs; for lite, the profile's chat model is in the chosen model folder (either manifest layout). The downloaded models are not part of it: they come later, and `--check --models` checks them. |
| First start | After a passing check, an interactive Setup starts the launcher, which downloads the models with a window that shows its progress (§9.7). A silent install starts nothing, unless `/DOWNLOADMODELS=yes`: then it starts `--download-models` in the background and exits without waiting. |
| Exit code | 0 when the install and its check passed; 9 when the check failed (`GetCustomSetupExitCode`), so a deployment script sees it; 1 to 8 are Inno Setup's own. |
| Uninstall | Removes the program folder and the data folder's `cache\`. It asks whether to delete the students' books, profiles, history and logs, and the downloaded models, too, and keeps them by default, so a reinstall needs no download. A silent uninstall keeps them. |

#### 9.5 Install layout

```text
%LOCALAPPDATA%\Programs\AITutor-Test\     the program, per Windows user
├── python\                               CPython 3.12, every wheel and ai-tutor-backend, the VC++
│                                         runtime DLLs; .pyc files shipped
├── ollama\                               ollama.exe 0.40.0 and lib\ollama\ CPU runners (online only)
├── web\                                  the built UI, served by tutor-api
├── profiles\reference-8gb.toml
├── launcher\                             aitutor_launcher.py, aitutor_models.py, aitutor.ico
└── config\                               build.json, manifest.json, expected-files.json, models.json,
                                          models.ini, vc-crt.json (payload);
                                          launcher.json, device.json (written by Setup)

%LOCALAPPDATA%\AITutor-Test\              kept on uninstall by default
├── data\                                 user-library.db (textbooks and ingestion jobs), tutor.db (profiles, chats)
├── logs\                                 launcher.log, models.log, backend.log, turns-backend.csv,
│                                         backend.stdio.log, ollama.log, stt_latency.jsonl
├── models\                               downloaded on the first start (§9.7)
│   ├── ollama\                           qwen3.5:2b-q4_K_M, as Ollama reads it (online only)
│   ├── embeddings\e5-small\              multilingual-e5-small (lite: copied in at install, or downloaded)
│   ├── stt\                              canary-180m-flash-int8\, with model-manifest.json
│   ├── tts\                              Piper en_IN-indian_accent_60: model.onnx, model.json
│   ├── .models-state.json                each file verified in place, and its SHA-256
│   └── download-status.json              how far the last download got
├── cache\huggingface\                    HF_HOME, never downloaded into
└── Browser\                              the app window's own Chrome or Edge profile
```

```mermaid
flowchart LR
  subgraph pf["LOCALAPPDATA/Programs/AITutor-Test · the program"]
    py["python<br/>CPython 3.12 + wheels + ai-tutor-backend<br/>+ VC++ runtime DLLs"]
    ol["ollama<br/>Ollama 0.40, CPU runners · online only"]
    web["web<br/>built UI"]
    lc["launcher · profiles · config<br/>models.json"]
  end
  subgraph poc["Program Files/AITutor · the POC, never changed"]
    pol["runtime/ollama/ollama.exe"]
    pom["runtime/models/ollama"]
  end
  subgraph la["LOCALAPPDATA/AITutor-Test · the user's data"]
    mo["models<br/>ollama (online only) · embeddings/e5-small<br/>stt · tts"]
    db[("data<br/>user-library.db · tutor.db")]
    lg[["logs"]]
  end
  hosts["Hugging Face · GitHub<br/>registry.ollama.ai"]
  subgraph procs["Processes · loopback only"]
    p1["pythonw.exe aitutor_launcher.py<br/>owns the Job Object"]
    p2["ollama.exe serve<br/>127.0.0.1:11435"]
    p3["python.exe -m ai_tutor.api.serve<br/>127.0.0.1:8756<br/>E5, STT and TTS in process"]
    p4["chrome or msedge --app<br/>profile in LOCALAPPDATA"]
  end
  lc --> p1
  hosts -. "first start only:<br/>resumable, SHA-256 checked" .-> p1
  p1 -- downloads --> mo
  p1 -- starts --> p2
  p1 -- starts --> p3
  p1 -. "opens, outside the job" .-> p4
  ol -- online --> p2
  pol -. lite .-> p2
  pom -. lite .-> p2
  mo --> p2
  py --> p3
  mo --> p3
  web --> p3
  p3 --> db
  p3 --> lg
  p4 -- "HTTP · SSE · WebSocket" --> p3
  p3 -- "/api/chat" --> p2
```

Test builds install **beside** the POC, which owns `C:\Program Files\AITutor`,
`C:\ProgramData\AITutor` and the "AI Tutor" shortcuts. A test build has its own folders and its
own shortcuts, **AI Tutor (test build)** on the desktop and in the Start menu, and **AI Tutor
(test build) Logs**, which opens the log viewer (§6) on the logs folder. The POC and a test build
use the same ports, so only one runs at a time.

#### 9.6 The textbook library

The curated library (`library.db`, 05 §6) does not exist yet, so test builds ship a pre-built
NCERT library as the **student** library, `user-library.db`:

- It is a release file of this repository, `library-2026-10-15`, too big for git: 354 books for
  Classes 8–12, 31,125 passages, embedded with E5 at the revision the build ships. It was
  compacted (`VACUUM`) and switched to a rollback journal, so the 75 MB `.db` is the whole library.
- `packaging/pins/content.json` pins the zip and the database inside it. The build stops on any
  mismatch, or if the library was embedded with another model.
- Setup installs it on a laptop that has no `user-library.db`. A laptop that has one keeps it,
  with any books students added there, unless the tester ticks **Replace the textbook library on
  this laptop** or a silent install passes `/LIBRARY=replace`. Uninstalling never removes it.

A stale `-wal` file is the one way a replaced library breaks silently: SQLite replays it over the
new `.db`, and the library reads as empty with no error. Three things prevent it:

1. Setup deletes `user-library.db-wal` and `-shm` before it installs a library.
2. tutor-api empties the WAL after every write to the library and its job table
   (`PRAGMA wal_checkpoint(TRUNCATE)`), so even a killed backend leaves nothing to replay.
3. The launcher stops tutor-api gracefully, so it closes its databases (§9.7).

At every start tutor-api logs `library.opened` with the file, its books, and its passages per grade
and subject. It is a warning when the library is empty (15 §3.3, §7).

#### 9.7 The interim launcher

```mermaid
sequenceDiagram
  autonumber
  participant S as Student
  participant L as Launcher (pythonw.exe)
  participant O as Ollama
  participant B as tutor-api
  participant W as Chrome or Edge window

  S->>L: AI Tutor (test build) shortcut
  L->>L: take mutex Global\AITutor-Test.Launcher, create the Job Object
  opt a model in config/models.json is not in place and verified
    L->>L: download window: each file to .part, resumed with Range, SHA-256 checked, moved into place
    Note over S,L: Cancel, or closing the window, keeps what arrived for the next start
  end
  L->>L: "Starting…" window, check ports 11435 and 8756 are free
  L->>O: ollama serve, in the job
  loop backoff 100 ms doubling to 2 s, up to 60 s
    L->>O: GET /api/version
  end
  L->>B: python -m ai_tutor.api.serve, in the job, with the control token
  loop backoff, up to 300 s
    L->>B: GET /health
  end
  L->>W: --app=http://127.0.0.1:8756/ with its own profile
  W->>B: the UI, then /api/v1/...
  Note over L,B: every 2 s: a child that exited on its own is restarted, once
  S->>W: closes the window
  L->>B: POST /internal/shutdown, Bearer token
  B-->>L: 202
  B->>B: uvicorn stops, open requests get 5 s, the lifespan closes the databases, the process exits
  Note over L,B: not exited within 10 s, or the request failed: the launcher ends tutor-api by force
  L->>O: terminate
  L->>L: close the Job Object, so anything left ends
```

| Concern | As built |
|---|---|
| Single instance | Mutex `Global\AITutor-Test.Launcher`, named after `launcher.json`. A second start, or any start while `/health` answers, only opens another window. |
| Models | Before anything starts, every file `config\models.json` lists must be in place and recorded as verified; whatever is not is downloaded first (below). |
| Pre-flight | Port 11435 or 8756 in use stops the start with a message. There is no program manifest check at start; Setup's `--check` covers the install. |
| Readiness | Ollama gets 60 s; tutor-api gets 300 s, because the first start on a slow laptop loads E5 and the speech models. A small Tk "Starting…" window shows meanwhile. |
| Job Object | Ollama and tutor-api join a job with `KILL_ON_JOB_CLOSE`, and Ollama's runners inherit it, so nothing outlives the launcher, however it ends. The browser stays outside the job. |
| Window | Chrome, then Edge; otherwise the default browser, which cannot be watched. `--app=http://127.0.0.1:8756/`, `--user-data-dir` in `%LOCALAPPDATA%\AITutor-Test\Browser`, `--disable-extensions`, `--no-first-run`, `--no-default-browser-check`. |
| Window closed | The browser can hand the window to a process it already runs for that profile and exit at once, so the launcher watches the profile's `lockfile` (Windows) or `SingletonLock` (macOS) rather than its child. |
| Supervision | A child that exits on its own is restarted once. A second exit is logged and left: the window shows the tutor as unavailable. |
| Stop | `POST /internal/shutdown` with the per-start token, then up to 10 s for tutor-api to exit. If the request fails or the time runs out, the process is ended by force. Then Ollama is terminated and the job closed. |
| Errors | One sentence in a Windows message box, with the path of `launcher.log`. |
| Logs | `launcher.log`, plain text, rotated at 1 MB × 3; the downloads also go to `models.log`. `ollama.log` and `backend.stdio.log` are the children's output; the previous run's copy is kept as `.1`. |
| Flags | `--check` (Setup's install check; `--check --models` also checks the models), `--download-models` (download and check the models with no window, then exit with a code that says how it went) and `--no-browser` (support and tests). `AITUTOR_LAUNCHER_PYTHON`, `AITUTOR_LAUNCHER_OLLAMA`, `AITUTOR_LAUNCHER_OLLAMA_MODELS` and `AITUTOR_DATA_DIR` replace the bundled paths for a smoke test outside Windows. |

**The first-start download** (`launcher\aitutor_models.py`, standard library only) follows Ella
Desktop's model delivery. It runs before anything else, from the launcher's window, from
`--download-models`, or in the background after a silent install with `/DOWNLOADMODELS=yes`:

| Concern | As built |
|---|---|
| What | `config\models.json`, written by the payload build from the pins: each file's address (Hugging Face at a pinned revision, GitHub, or the Ollama registry by digest), destination under `<data>\models`, size and SHA-256, smallest group first. Lite leaves out the chat model. |
| In place | A file is in place when it exists at its size and `.models-state.json` records its SHA-256. A file at the right size but not recorded (copied in by hand, or lite's E5) is hashed once and kept if it is the pinned one. A newer build that pins a different file downloads that file. |
| Resuming | Each file is written to `<file>.part`. An attempt with a partial file asks for the rest (`Range: bytes=N-`) and appends on `206`; a `200` starts the file again; a `416` whose length matches the partial file finishes it. Every attempt asks the published address again, because the registry and Hugging Face redirect to signed CDN addresses that expire. |
| Checking | The SHA-256 is computed as the bytes arrive (over the partial file first, when resuming). Only a file of the pinned size and SHA-256 is moved into place (`os.replace`, retried for 5 s while an antivirus scanner holds it). A file that fails is deleted, so it is never resumed forever. Generated files (Canary's `model-manifest.json`, the Ollama manifest) are written once their group is whole, so Ollama never sees a model with missing blobs. |
| Failures | A read that stalls for 60 s, a dropped connection and 408, 429 or 5xx are retried 5 times, 5, 10, 20 and 40 s apart, keeping what arrived. A refusal, or an answer of the wrong length (a school filter, a Wi-Fi sign-in page), a full disk and a failed checksum stop at once. The window says which, in a sentence, with **Try again**. Free space for what is left plus 1 GB is checked before the download starts. |
| One at a time | An exclusive lock on `<data>\models\.download.lock`. A launcher that finds another download running, such as Setup's background one, shows its progress from `download-status.json` until it ends, then checks what it left. |
| Network | The Windows proxy settings and certificate store, through Python's `urllib`. A PAC-only proxy is not supported. |
| `--download-models` exit codes | 0 all in place; 10 network or busy; 11 blocked; 12 disk; 13 checksum; 14 another download running; 130 stopped with Ctrl+C. |

The launcher starts each child with no console window (`CREATE_NO_WINDOW`), in the data folder,
with this environment:

| Process | Variable | Value |
|---|---|---|
| Ollama | `OLLAMA_HOST` | `127.0.0.1:11435`: never 11434, so it does not collide with a separately installed Ollama |
| | `OLLAMA_MODELS` | `launcher.json`'s model folder: `<data>\models\ollama`, or lite's choice |
| | `OLLAMA_NOPRUNE`, `OLLAMA_MAX_LOADED_MODELS`, `OLLAMA_NUM_PARALLEL` | `1`, `1`, `1`. Blobs downloaded before their manifest must not be pruned, lite's model folder is read-only, and Ollama runs the chat model only. |
| tutor-api | `PACKAGED` | `true` |
| | `AITUTOR_PROFILE` | `<app>\profiles\reference-8gb.toml` |
| | `AITUTOR_MODELS_DIR`, `AITUTOR_EMBEDDING_MODEL_PATH`, `AI_TUTOR_TTS_MODEL_DIR` | `<data>\models`, its `embeddings\e5-small` and its `tts` |
| | `AITUTOR_DB_PATH`, `AITUTOR_TUTOR_DB_PATH` | `<data>\data\user-library.db`, `<data>\data\tutor.db` |
| | `AITUTOR_LOG_DIR` | `<data>\logs` |
| | `WEB_DIR` | `<app>\web` |
| | `BIND_HOST`, `BIND_PORT` | `127.0.0.1`, `8756` |
| | `AITUTOR_CONTROL_TOKEN` | 32 random bytes, new at each start |
| | `AITUTOR_BUILD_ID` | The commit in `config\build.json`, such as `fb490d8` |
| | `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HOME` | `1`, `1`, `<data>\cache\huggingface` |
| | `PYTHONUTF8`, `PYTHONDONTWRITEBYTECODE`, `PYTHONNOUSERSITE` | `1`: the app's `.pyc` files ship prebuilt, matching its manifest |

#### 9.8 What tutor-api does for a packaged build

| Behaviour | Where | Why |
|---|---|---|
| Entry point `python -m ai_tutor.api.serve`: one uvicorn worker on `BIND_HOST`:`BIND_PORT`, no access log | `api/serve.py` | The turn gate, the STT stream and the ingestion queue live in one process (02 §6). |
| Refuses a non-loopback `BIND_HOST` when `PACKAGED` | `api/serve.py` | Loopback only (09 §3). |
| `GET /health` answers `{status, version}` as soon as the process serves requests | `api/routes/health.py` | The launcher polls it before opening the window (03 §1). |
| Serves the built UI from `WEB_DIR` at `/`, after every API route; a `WEB_DIR` without `index.html` stops the start | `api/web.py` | The window and the API share one origin. |
| `/docs`, `/redoc` and `/openapi.json` are off when `PACKAGED` | `api/main.py` | No API browser on a student's laptop (03 §1). |
| `POST /internal/shutdown`: 404 without the launcher's token; otherwise logs `app.stopping` and tells uvicorn to exit, which gives open requests 5 s, then the lifespan closes the databases | `api/routes/internal.py`, `api/serve.py` | Windows has no polite signal for a process without a console (12 §4, §7). |
| Empties the WAL after every write to the library and the job table | `rag/providers/sqlite_vec`, `storage/providers/sqlite/jobs.py` | §9.6. |
| Logs `library.opened` at start | `api/main.py` | An empty or misplaced library otherwise shows only as retrievals that find nothing (15 §3.3). |
| `app_version` adds `AITUTOR_BUILD_ID`, such as `0.1.0+fb490d8`; `GET /api/v1/system/info` returns it, and the welcome screen and chat sidebar show it | `api/telemetry/run.py`, `api/routes/v1/system.py`, `frontend/src/shared/components/AppVersion.tsx` | A tester can say which build they used. |
| `tutor.db` from `AITUTOR_TUTOR_DB_PATH`; the STT latency log in `AITUTOR_LOG_DIR` | `composition/build.py`, `speech/latency_log.py` | Profiles and chats survive restarts, and nothing writes beside the read-only code. |

`api/tests/test_packaged.py` covers the health route, the UI mount, the hidden docs, the control
token and the shutdown route, and the build id in the version.

#### 9.9 How test builds differ from the target

| Area | Target (§1–§8, 12) | Test build today |
|---|---|---|
| Installer | WiX MSI and Burn bundle | Inno Setup: one `.exe`, one screen, unsigned, per user without administrator rights; scriptable with `/VERYSILENT` and exit codes |
| Models | Ship with the install, nothing downloaded (01 §3) | Downloaded on the first start from their pinned sources, resumable and SHA-256 checked (§9.7) |
| Launcher | `AITutor.exe`, Go, signed, tray icon (12) | `aitutor_launcher.py` on the bundled `pythonw.exe`, standard library only, no tray |
| Folders | `Program Files\AITutor` holds the runtime; `ProgramData\AITutor` holds versioned `app\` and `content\`, and `state\` | Per user: `%LOCALAPPDATA%\Programs\AITutor-Test` holds runtime and app; `%LOCALAPPDATA%\AITutor-Test` holds `data\`, `logs\`, `models\` and `cache\` |
| Updates | Signed packages from the inbox, with rollback (§5) | None: a new build is installed over the old one, which replaces the app and keeps the data |
| Manifest | Signed `runtime\payload.json`, checked at every start | Unsigned `config\manifest.json` and `build.json`; Setup's `--check` checks that the expected files exist |
| Curated library | `content\current\library.db`, read-only | None yet; the NCERT library ships as the student library (§9.6) |
| State database | `state.db`: sessions, turns, jobs | `tutor.db` (profiles, chats); ingestion jobs are in `user-library.db` |
| Embeddings | Ollama runs the embedding model (01 §6) | E5 runs inside tutor-api on ONNX Runtime, so Ollama loads one model |
| Closing the window | The backend keeps running; idle shutdown after 30 minutes (§4) | Stops everything and frees the memory: the window's lifetime is the app's |
| Single instance | Mutex and a named-pipe hand-off; a message for another Windows account | Mutex; a second start opens another window |
| Crash | Restart once; a second crash within 5 minutes stops the stack and shows it in the tray | Restart each child once; a second crash is logged and left |
| Control channel | `/internal/activity` and `/internal/shutdown` (12 §7) | `/internal/shutdown` only |
| Logs | JSON lines, rotated 5 × 5 MB, children read through pipes | Plain-text `launcher.log` rotated 1 MB × 3; each child's output file keeps one previous copy |
| Support bundle | "Collect logs for support" in the tray | By hand: zip `logs\` and Setup's log from `%TEMP%`. The Logs shortcut opens the log viewer. |
| Site settings | `config\site.json`, allow-listed overrides | Only a site ID in `device.json`, not yet read |

#### 9.10 Known limits

- **AppLocker.** The program runs from `%LOCALAPPDATA%\Programs`. A school image whose AppLocker
  rules allow programs only from Program Files and Windows (the default rules, 01 §3) blocks it;
  such a laptop needs an exception or a per-machine build.
- **Per Windows user.** Each account that uses the AI Tutor installs it and downloads the models
  (2.5 GB) itself.
- **Internet once.** The first start needs about 2.5 GB of internet (lite about 0.7 GB). A laptop
  that never has internet needs another laptop's `models` folder copied into place before its
  first start; the launcher checks each file and downloads nothing.
- **Unsigned.** SmartScreen warns about an unknown publisher, and a school image with AppLocker
  publisher rules may block it (D-8, R-10).
- **Licences are not cleared** (D-3). The Piper voice, espeak-ng (GPL-3.0) and the NCERT text ship
  inside the build or are downloaded by it. Test builds are for internal testing only, not for
  schools.
- **Memory.** The previous Mac measurement (about 3.7 GB after a few questions) predates the
  ONNX migration and included the PyTorch runtime. Re-measure tutor-api and the full stack on the
  reference 8 GB laptop before revising the memory budget (R-1).
- **Lite runs whichever Ollama it was given**, usually the POC's 0.32.15, while every other test of
  this backend used 0.40.0. If lite misbehaves, the online variant is the comparison. Moving or
  uninstalling that Ollama breaks a lite install until lite is installed again.

## 09 · Security and privacy

> **Status:** Draft v0.1 · **Owner:** Architecture, with legal for §4.3 and §5 · **Last reviewed:** not yet

### 1. What we protect

| Asset | Why it matters |
|---|---|
| Students' questions and history | Personal to a child; on shared laptops, visible to the next student |
| Books a student added | Their files; may contain notes |
| The laptop's CPU and memory | A local API that anyone can drive could make the laptop unusable |
| Installed software and models | A tampered model or update could say anything to a child |
| The curated corpus | Wrong or altered content teaches wrong things |

The design has no accounts and, offline, no network traffic at runtime. That removes most of the
usual attack surface. The optional online model (ADR-0013) adds one: NavGurukul's gateway on
Supabase, the DeepSeek key it holds, each laptop's token, and students' questions on their way to
DeepSeek (T17–T23). What remains is the local API and its inputs (a browser can be steered into
calling it), the update channel, and the shared laptop itself.

### 2. Threats and controls

| # | Threat | Control | Status |
|---|---|---|---|
| T1 | Another device on the school Wi-Fi calls the API | Bind to `127.0.0.1` only | In POC |
| T2 | A web page the student visits points its own hostname at 127.0.0.1 and talks to the API (DNS rebinding) | Reject any `Host` header that is not loopback (`421 HOST_REJECTED`) | In POC (`guards.py`) |
| T3 | A web page submits a form to the API, for example an 80 MB PDF upload (multipart is a CORS "simple" request, so no preflight blocks it) | Reject writes whose `Sec-Fetch-Site` is not `same-origin` or `none` (`403 CROSS_SITE_REJECTED`) | In POC |
| T4 | A web page opens the STT WebSocket and streams audio or holds the engine busy | Check `Origin` on the WebSocket handshake; close 1008 if it is not the app's origin. WebSockets bypass CORS, so this check is the only defence. | **New** |
| T5 | A web page reads history through a GET | No CORS headers in packaged builds (the browser blocks cross-origin reads), plus T2 | In POC |
| T6 | A malformed or hostile PDF exploits the parser, or exhausts memory or CPU | Content-sniffed `%PDF-` check, 80 MB and 600-page limits, parse in a worker process at below-normal priority with a 15-minute kill, one job at a time | Limits in POC; **worker is new** |
| T7 | Text inside a student's PDF tries to instruct the model ("ignore your rules…") | The model has no tools and no actions; its output goes only to the same student. The system prompt restricts answers to the context. Accepted risk, reviewed if tools are ever added. | Accepted |
| T8 | A tampered update package is dropped in the inbox | Ed25519 signature over a manifest of SHA-256s, verified by the launcher before anything is extracted (08 §5) | **New** |
| T9 | Someone without admin rights replaces the runtime or models | Program Files ACL (Users read and execute only); models verified against pinned SHA-256s at install | ACL in POC; **verify at install is new** |
| T10 | A vulnerable dependency | Pinned versions, `pip-audit` and `npm audit` in CI, an SBOM (CycloneDX) per release | **New** |
| T11 | The model says something inappropriate to a child | Answers only from textbook context, declines otherwise; curated corpus reviewed by subject teachers; red-team prompts in the evaluation set (10 §5) | Partly in POC |
| T12 | The next student on a shared laptop reads the previous student's questions | "Clear history" control, 30-day retention, optional "new student" mode (D-4) | **New** |
| T13 | Logs or support bundles leak a student's questions | CSVs carry timings only; the prompt log is off in packaged builds; the support bundle excludes `state\` | In POC; **bundle rule new** |
| T14 | A web page calls the launcher's control routes to stop the tutor or read its activity | `/internal/*` require a 256-bit token generated at each launch and passed only through the backend's environment; 404 without it (12 §7) | **New** |
| T15 | Endpoint protection blocks or flags the launcher | No PowerShell at runtime (the POC ran it with `-ExecutionPolicy Bypass`); `AITutor.exe` is Authenticode-signed (D-8) | **New** |
| T16 | Orphaned processes keep memory and ports after a crash | Every child process runs in the launcher's Job Object, which Windows closes with the launcher | **New** |
| T17 | The DeepSeek API key leaks and someone spends our balance | The key is only a Supabase secret of the gateway project: never on a laptop, in the installer or in Git. A DeepSeek account used only by the gateway, with a low prepaid balance, no auto-recharge and a spend alert | Secret: in code. **Account, balance and alert: open** |
| T18 | Anyone with the installer registers laptops, or scripts the gateway, to spend our balance or to use it as a free DeepSeek | Each answer reserves its most possible cost against the laptop's daily limit and the one for all laptops, in one atomic database call, before DeepSeek is asked; a stopped answer is charged an estimate, never 0; per laptop 6 questions a minute and 2 answers at once; `max_tokens` and prompt size capped; new laptops per hour capped (`supabase/README.md`). The gateway still forwards the caller's own messages | In code. **Per-IP registration limits and an atomic registration check: open (M4)**. Open proxy: accepted, bounded by the limits |
| T19 | A laptop's token is copied off it | The token is in that Windows user's `online.json`, readable by them. It can spend only that laptop's daily limit. Turning the laptop off (`tutor_devices.enabled`) stops all its tokens, and it gets no new one by registering again | Accepted |
| T20 | Students' questions are read on their way to DeepSeek | HTTPS from the laptop to Supabase and from Supabase to DeepSeek. The gateway stores no question or answer text, only counts and timings | In code |
| T21 | DeepSeek keeps students' questions, on servers in China | The installer says so before installing (gateway builds only). No student name goes in the prompt: only the class and subject, the question, its textbook passages and the last few turns. Sign-off is D-10 | **Open: release blocker** |
| T22 | What the gateway stores identifies a student: the computer name, often a student's own name, and the public IP of every answer | Requirement 7 of the gateway decision allows counts and timings only | **Open (D-10): stop storing computer names; keep IPs only as long as the limits need them** |
| T23 | The gateway is down, paused or out of balance | Every failure before the first word falls back to Ollama on the same question; the laptop then skips the online model for as long as the failure says (UTC midnight for a used-up limit, an hour for a refused token) or 60 s. The gateway project must be on Supabase Pro, which never pauses (D-11) | Fallback: in code. **Plan: open** |

### 3. HTTP hardening

Applied by middleware to every response in packaged builds:

| Header | Value |
|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self' ws://127.0.0.1:8756; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `no-referrer` |
| `Permissions-Policy` | `microphone=(self), camera=(), geolocation=()` |
| `Cache-Control` | `no-store` on every `/api/*` response |

Also in packaged builds: `/docs`, `/redoc`, `/openapi.json` and `/api/v1/dev/*` are off, and so
is CORS (same origin only). The POC already turns off the docs and CORS when packaged, and sets
`Cache-Control` on the UI's files. The other headers in the table and the dev-route switch are new.

### 4. Privacy

#### 4.1 Data inventory

| Data | Where | Kept | Who can see it |
|---|---|---|---|
| Questions and answers | `state.db` `turns` | 30 days, or until "Clear history" | Anyone using that laptop |
| Grade, subject, optional display name | `state.db` `sessions` | Same as above | Same |
| Microphone audio | Memory only, one utterance | Seconds | Nobody: never written to disk |
| Books a student added | `user-library.db`, `state\uploads` | Until deleted | Anyone using that laptop |
| Timing CSVs | `logs\` | 90 days | Support, through the logs bundle. No text, no identity. |
| Online questions: the class and subject, the question, its textbook passages, the last few turns | Sent, when the laptop is online, through the gateway to DeepSeek | Not on the gateway. At DeepSeek, as its policy says: servers in China | DeepSeek |
| Laptop registration: computer name, laptop id (a hash of Windows' MachineGuid), public IP | Gateway database, `tutor_devices` | Until deleted by hand | NavGurukul's gateway admins |
| Per online answer: token counts, timings, public IP | Gateway database, `tutor_usage`, `tutor_daily_usage` | Until deleted by hand (no purge yet) | Same |
| The laptop's gateway token | `online.json` in the data folder | Until the laptop registers again | That Windows user |

Offline, nothing is sent anywhere. There is no analytics, no crash reporting service, and no
update check that phones home. Updates arrive only by someone copying a package into the inbox.
The one thing that leaves the laptop is the optional online model's traffic above (ADR-0013).

#### 4.2 Shared laptops

School laptops are shared, and every Windows account on a laptop shares ProgramData. v1 therefore:

- shows a **Clear history** control in Settings (deletes all sessions and turns),
- purges history older than 30 days,
- keeps no identity: the display name is optional and only shown on screen.

Whether to add a "new student" mode that starts a clean session and hides earlier history is
decision D-4. Per-student profiles would mean storing identity, which v1 avoids.

#### 4.3 Children's data

Users are minors. India's Digital Personal Data Protection Act, 2023 sets stricter rules for
children's personal data, including verifiable parental consent. Offline, nothing leaves the
laptop, no identity is collected, and history can be cleared, so exposure is low by design. The
online model changes this: students' questions go to DeepSeek, in China, and the gateway keeps
computer names and IPs (T21, T22). **Leadership and legal must sign off on the online model (D-10),
and legal review must confirm the rest, before the pilot.** The STT evaluation recordings (04 §5.3) are the one
place we collect children's voices: they need written consent from a parent or guardian and are
stored only in the project's evaluation store, never on student laptops.

### 5. Licences and content rights

| Component | Licence | Status |
|---|---|---|
| Ollama | MIT | OK |
| qwen3.5:2b, qwen2.5:1.5b | Apache-2.0 (per the POC's `pins.json` note) | OK |
| nomic-embed-text | Apache-2.0 | OK |
| sherpa-onnx | Apache-2.0 | OK |
| Whisper base.en weights | MIT | OK |
| Silero VAD | MIT | OK |
| sqlite-vec | MIT / Apache-2.0 | OK |
| pypdf | BSD-3-Clause | OK |
| React, Vite | MIT | OK |
| Go standard library, `golang.org/x/sys` (launcher) | BSD-3-Clause | OK |
| `fyne.io/systray` (launcher tray) | Apache-2.0 | OK |
| `github.com/Microsoft/go-winio`, `gopkg.in/natefinch/lumberjack.v2` (launcher) | MIT | OK |
| **espeak-ng** (phonemizer the Piper voice needs, shipped as `espeak-ng-data`) | GPL-3.0 | **Review.** Already recorded as a pre-rollout blocker in `packaging/README.md`. Legal decides whether shipping it alongside the app is acceptable, and what source offer it needs. |
| **Indian_accent_60 voice** (`navgurukul-ai/Indian_accent_60`) | Not stated upstream: no licence file, no tag | **Blocker.** The publisher must add a licence. If that is our organisation, publish one. |
| **NCERT textbooks** (their text is stored in `library.db`) | © NCERT | **Blocker.** Redistributing the extracted text to schools needs NCERT's permission, or a legal opinion that the use is covered. |

Every new dependency or model adds a row here in the same pull request (07 §6).

## 10 · Quality and testing

> **Status:** Draft v0.1 · **Owner:** QA lead · **Last reviewed:** not yet

### 1. What has to be true for a release

1. The code does what it says: tests.
2. The tutor answers from the textbook, not from imagination: evaluations.
3. It is fast enough and fits in memory on the reference laptop: measurements.
4. It installs, updates and runs with no network: packaging checks.

Tests run in CI on every pull request. Evaluations and measurements run on the build machine and
the reference laptop, and gate a release (§6).

### 2. Test layers

```mermaid
flowchart TB
  e2e["End-to-end · Playwright<br/>UI + backend with fake models<br/>~15 flows"]
  contract["Contract · pytest<br/>every endpoint and SSE event<br/>against openapi.yaml"]
  integ["Integration · pytest<br/>real SQLite + sqlite-vec, real worker process,<br/>fake Ollama HTTP server, recorded streams"]
  unit["Unit · pytest and Vitest<br/>domain rules, services with fakes,<br/>UI state machine and sentence splitter"]
  slow["Slow, nightly · real models<br/>sherpa STT/TTS, Ollama with the pinned models"]
  e2e --- contract --- integ --- unit
  slow -. "nightly, reference laptop" .- integ
```

| Layer | Covers | Must include |
|---|---|---|
| Unit (components) | Each component's rules and workflow, in its `tests/` folder, with fakes | Prompt layout for every template set (`tutor/tests/test_prompts.py`), passage shortening and budget, speech text rules (one case per row of 04 §6.2), error mapping, governor rules, profile validation |
| Conformance kits | Every provider (14 §10) | The port's kit, against a real or recorded engine. The fakes pass the same kits. |
| Unit (UI) | `sentences.ts`, `turnMachine.ts`, `sse.ts`, `http.ts` | Every transition in 04 §4; SSE frames split across chunks; problem+json parsing |
| Integration | Adapters against real SQLite, the worker process, a fake Ollama server | Ingest a fixture PDF end to end; duplicate rejected; cancel mid-embedding rolls back; crash recovery marks jobs interrupted; search filters by grade, subject and `active` status; client disconnect stops generation and frees the turn gate |
| Contract | All 28 public HTTP operations and the three SSE streams | Each response body and each event's `data` validates against `openapi.yaml`; every documented error code is reachable |
| End-to-end | The UI in Chromium against the backend with fake models | Ask by text; ask by voice using a WAV fixture fed into the mic; stop mid-answer; add a book and watch progress; delete a book; clear history; model unavailable; speech unavailable |
| Slow (nightly) | Real sherpa-onnx models, real Ollama | STT on 20 recorded clips; TTS on 20 sentences; a 5-question turn run |
| Launcher | `launcher/` (Go) | Update verification, switch and rollback; restart policy; second-instance hand-off; no child process survives the launcher being killed (12 §10) |

**Fakes** live in each component's `testing` package and implement its ports (14 §3): `FakeChatModel`
streams scripted tokens with configurable delays, `FakeEmbeddingModel` returns deterministic vectors
derived from a hash of the text, `InMemoryVectorIndex` stores vectors in a list, `FakeSpeech` returns
scripted transcripts for given audio fixtures and short silent WAVs. `backend/profiles/test.toml` selects
them all, so the API and end-to-end suites run in minutes on a CI runner with no models.

### 3. Offline guarantee test

The end-to-end and integration suites run with a socket guard: any attempt to open a
non-loopback connection fails the test. On the reference laptop the release check also runs the
benchmark with the network adapter disabled.

### 4. CI pipeline

```mermaid
flowchart LR
  pr["Pull request"] --> lint["Lint and types<br/>ruff · mypy · import-linter<br/>oxlint · tsc"]
  pr --> ut["Unit tests<br/>pytest · vitest"]
  pr --> kits["Conformance kits<br/>matrix over providers"]
  kits --> merge
  pr --> it["Integration +<br/>contract tests"]
  pr --> api["OpenAPI diff<br/>spec vs generated"]
  pr --> sec["pip-audit · npm audit<br/>licence check"]
  pr --> go["Launcher<br/>gofmt · vet · go test<br/>Windows integration"]
  go --> merge
  lint --> e2e["Build UI<br/>Playwright e2e<br/>fake models"]
  ut --> e2e
  it --> e2e
  e2e --> merge{"All green"}
  api --> merge
  sec --> merge
  merge --> main["main"]
  main --> nightly["Nightly on the reference laptop<br/>slow tests + latency and memory benchmark"]
  main --> tag["Release tag"]
  tag --> sign["Build and sign<br/>AITutor.exe"]
  sign --> payload["backend/tools/payload<br/>pins verified by SHA-256"]
  payload --> inst["installer.yml<br/>MSI + bundle"]
  inst --> smoke["Clean Windows VM smoke test"]
```

- **OpenAPI diff:** export the app's schema, normalize, compare with `docs/architecture/openapi.yaml`.
  Any difference fails unless it is on a short, reviewed allow-list (for example FastAPI's
  automatic validation error schema).
- **Reference laptop runner:** a self-hosted Windows runner on a reference laptop, plugged in, on
  the best-performance power plan. Benchmarks are paced like a student: a pause between
  questions, because back-to-back runs read 21–27 % slower once the laptop throttles (measured,
  exp006).

### 5. Evaluations

Every suite runs against a profile (14 §5). Comparing two engines or two RAG set-ups means running
the same suite with two profiles; the `profile` column in the turn CSVs keeps the results apart.

| Suite | What it measures | Data | Tool |
|---|---|---|---|
| Retrieval | Hit rate at 2: is the expected book and page range among the passages sent? | Gold questions per grade and subject (`content/eval/retrieval/`), ≥ 20 per grade-subject in Phase A | New script in `backend/tools/evals/` |
| Groundedness | Share of answer claims supported by the passages given; contradictions | Gold sets (`content/eval/groundedness/`, from `docs/groundedness/`) | The POC's claim-level harness with an LLM judge, moved to `backend/tools/evals/` |
| STT | Word error rate, decode time | 150 recorded student questions (04 §5.3) | New script over sherpa-onnx |
| TTS | Pronunciation of subject vocabulary and formulas | 100 sentences from the corpus; a listening checklist scored by two people | Manual, per voice or normalizer change |
| Latency | `stt_final_ms`, `ttft_ms`, `first_audio_ms`, `full_reply_ms` at p50 and p90 | The 20-question set used in the 5 Oct A/B (8 short, 3 follow-up, 6 mid, 3 long), moved to `content/eval/latency/` | `backend/tools/evals/latency` (from the POC's `packaging/windows/benchmark.py`) |
| Memory | Peak working set of every tutor process, summed | A full benchmark run with speech on | New: sample every 1 s during the run |
| Safety | Off-topic and inappropriate prompts are declined or redirected | 50 red-team prompts written for school students | Same harness, checked by a person |

Known limitation of the groundedness judge: in calibration it let 22 % of false claims through
(`docs/groundedness/causes-and-improvements-2026-09-28.md`). Treat its score as a regression
signal between releases, not an absolute truth, and spot-check by hand. Hardening the judge is in
the backlog (11 §3).

### 6. Release gates

| Gate | Threshold | Where |
|---|---|---|
| Unit, integration, contract, end-to-end tests | All pass | CI |
| Import contracts, OpenAPI diff, audits | Pass, or a waiver recorded in the release notes | CI |
| Retrieval hit rate at 2 | ≥ 0.80 on Phase A, and no more than 2 points below the last release | Build machine |
| Groundedness | No more than 2 points below the last release; **zero contradictions** on the gold set | Build machine, pinned model |
| STT word error rate | ≤ 15 % | Reference laptop, on any STT model change |
| Latency | p50 and p90 within the targets in 01 §5.1 | Reference laptop, paced run |
| Peak memory, whole stack | ≤ 2.6 GiB, about 0.3 GiB below the 2.9 GiB measured free | Reference laptop |
| Offline | Zero non-loopback connections | CI socket guard and reference laptop |
| Installer | Install, launch, ask by voice, add a book, update, roll back, uninstall on a clean VM | VM, per release |
| Launcher | The release matrix in 12 §10 passes, including Constrained Language Mode and a killed launcher leaving no processes | VM, per release |
| Licences | No "Blocker" rows left in 09 §5 | Release checklist |

A release that fails a gate does not ship. Changing a threshold needs a pull request to this
document with the reason.

### 7. Definition of done (per pull request)

- Code, tests and docs change together: `openapi.yaml`, error codes, settings table, ADRs.
- New behaviour has a test at the lowest layer that can catch it.
- A change on the turn path (prompt, retrieval parameters, model options, speech threads) states
  its latency and memory effect, measured on the reference laptop, in the PR description.
- Logs carry `request_id` and `turn_id`. The timing CSVs gain columns only at the end.
- UI changes work with the keyboard, at 1280×800, and in both Chrome and Edge.
- No new network calls, no new unpinned dependency, and a licence row for anything new.

## 11 · Delivery plan

> **Status:** Draft v0.1 · **Owner:** Engineering manager · **Last reviewed:** not yet

The dates are indicative. They assume two backend engineers, one frontend engineer, one
speech/ML engineer and one content/evaluation engineer, with packaging and QA shared. Adjust them
once the team is confirmed.

### 1. Milestones

```mermaid
gantt
  title Indicative plan, from POC to pilot
  dateFormat YYYY-MM-DD
  axisFormat %d %b
  excludes weekends
  section Platform
  M0 Foundations                  :m0, 2026-10-12, 10d
  M2 Library and persistence      :m2, 2026-11-09, 10d
  M4 Hardening and release        :m4, 2026-11-23, 10d
  section Speech
  M1 Speech in the backend        :m1, 2026-10-26, 10d
  section Content
  M3 CBSE Phase A corpus          :m3, 2026-10-26, 15d
  section Pilot
  Pilot in 2–3 schools            :pilot, 2026-12-07, 20d
```

| Milestone | Delivers | Exit criteria |
|---|---|---|
| **M0 Foundations** (2 weeks) | The new repository (07): `backend/` uv workspace and `frontend/` scaffold; the six backend components with their ports, fakes and conformance kits; providers ported from the POC (Ollama, sqlite-vec, textbook-ingest, SQLite state); `api` v1 skeleton; reference, dev and test profiles; CI pipeline (10 §4); OpenAPI contract test. POC issues G1–G3, G6, G9 and G12 fixed while porting. Code-signing certificate requested (D-8). | CI green on `main`. **Full-stack memory and latency baseline on the reference laptop with speech models loaded.** D-1 and D-6 decided. |
| **M1 Speech in the backend** (2 weeks) | STT WebSocket with VAD and Whisper; TTS endpoint and speech-text normalizer; UI mic worklet, transcriber, player and new turn states; browser speech libraries removed; a second `ChatModel` provider (`llm/providers/openai_compat`, for llama.cpp's `llama-server`) built to pass the kit, not shipped (14 §10) | A voice turn works end to end in Chrome and Edge. D-2 decided by the gates in 04 §5.3. Speech budget in 04 §8 met. |
| **M2 Library and persistence** (2 weeks) | Curated and student libraries split; `state.db` for sessions, turns and jobs; ingestion worker, queue, job events, cancel and crash recovery; Library page; catalog endpoint; `AITutor.exe` core (single instance, Job Object, supervision) built alongside `launch.ps1` (12 §11) | A 300-page book can be added while the student asks questions, without slowing their answers beyond the targets. Restarting mid-ingestion recovers cleanly. |
| **M3 CBSE Phase A corpus** (3 weeks, in parallel) | Catalog for Classes 8–12 Phase A, dry-run report for every book, corpus build pipeline, gold questions (≥ 20 per grade and subject), first evaluation report | Release candidate `cbse-2026.1` passes the corpus gates (10 §6). Decision on R-3 (equations) recorded. |
| **M4 Hardening and release** (2 weeks) | Governor tuning, idle shutdown, security headers and WebSocket origin check, launcher updates with rollback and tray, signed `AITutor.exe`, installer shortcuts switched to it, speech models in the runtime layer, support runbook | Every release gate in 10 §6 green on the reference laptop, including the launcher release matrix (12 §10). Licence blockers (D-3) resolved. |
| **Pilot** (4 weeks) | Installed in 2–3 schools on reference-class laptops | Weekly log bundles reviewed; latency, memory and error rates within targets; student and teacher feedback collected |

### 2. Work by stream

| Stream | M0 | M1 | M2 | M4 |
|---|---|---|---|---|
| Backend | Workspace; component folders with ports, fakes and kits; providers ported; v1 routes; problem+json; turn gate; request ids; JSON logs | SpeechService, `sherpa` speech provider, thread pool; readiness events; `openai_compat` LLM provider passing the kit | Library split; state repository and migrations; ingestion worker, queue and SSE; recovery | Idle shutdown; security headers; WS origin check; performance tuning |
| Frontend | Generated API types; `api/http.ts` and `sse.ts`; feature folders | Mic worklet, `useTranscriber`, `useTts`, `usePlayer`; new turn state machine; barge-in | Library page, upload, job progress, book cards; grade and subject picker; Clear history | Accessibility pass; error states; Edge testing |
| Speech/ML | Memory and latency baseline; D-1 evaluation | STT test set recorded with consent; D-2 measurements; normalizer rules; voice speed tuning | Re-embed job; model pins | Final model pins; benchmark automation on the reference laptop |
| Content | Catalog draft; NCERT edition list confirmed; `textbook-ingest` README and CLI overlap default fixed (13 §10) | Dry runs, ingestion fixes in `textbook-ingest` | Corpus build pipeline; gold sets | Corpus release; teacher spot checks |
| Packaging/QA | CI pipeline; reference laptop runner; code-signing certificate requested | Speech models in the payload pins; `payload.json` manifest | Versioned app and content folders; `AITutor.exe` core: instance, Job Object, supervision, readiness | Launcher updates, rollback, tray, idle shutdown; signing; release matrix; clean-VM smoke test; support runbook |

### 3. Backlog after v1

| Item | Why | Notes |
|---|---|---|
| Skip the model when no passage clears the cut-off | Saves ~4 s on questions the books don't cover | Product decision D-7: a canned "not in your textbooks" reply loses small talk |
| Harden the groundedness judge | Its 22 % false-pass rate limits what the evaluation can prove | `docs/groundedness/causes-and-improvements-2026-09-28.md` §6, item 7 |
| Quiz and explain modes | Already prototyped (`/api/tutor/*`) | Needs its own latency and grounding design |
| Hindi and other Indian languages | Large part of the audience | 04 §9; needs on-demand model loading |
| int8 vectors | Cuts content updates by ~4× | Only if retrieval evaluation shows no loss |
| Update hub on the school LAN | Removes USB handling | The inbox design already allows it |
| Streaming STT with live partial text | Students see words as they speak | Only if the pilot shows a need |
| Move install-time actions into the MSI | Removes PowerShell from installation as well; `install.ps1` breaks under Constrained Language Mode | 12 §11 |

### 4. POC issues to fix while porting

The new repository ports the POC's code (07 §6). Fix these on the way; none should be carried over.

| # | Gap | Where | Fix | When |
|---|---|---|---|---|
| G1 | Any ingestion error other than `StoreUnavailable` raises `NameError` inside the error handler, because `pdf_text` is not imported. The job then stays in "extracting" or "embedding" forever with no error shown. | `apps/backend/app/services/rag/ingest.py:125` | Drop the stale `except pdf_text.PdfExtractionError` clause (`textbook_ingest.UnusableBook` is already handled). Add a test that forces an embedding failure. | M0, day 1 |
| G2 | `force_follow_up_prompt` defaults to `True`, while its comment says "Off by default". Every question is sent as a follow-up. It was set for the 5 Oct latency A/B. | `apps/backend/app/config.py:115` | Default to `False`. Add a test that the packaged defaults are production values. | M0, day 1 |
| G3 | `pdf_text.py`, `chunking.py`, `quality.py` remain although `libs/textbook-ingest` replaced them | `apps/backend/app/services/rag/` | Don't port them; move still-relevant tests to the library | M0 |
| G4 | Curated and student books share one `library.db`, so a content update would delete students' books | `config.py` `rag_db_path` | Split (ADR-0005) | M2 |
| G5 | Sessions and jobs live in memory and are lost on restart | `services/sessions.py`, `services/rag/ingest.py` | `state.db` | M2 |
| G6 | Two turns can run at once and compete for the CPU | `routers/chat.py` | Turn gate (02 §6) | M0 |
| G7 | Uploads are read whole into memory (`await file.read()`, up to 80 MB) | `routers/library.py` | Stream to disk while hashing | M2 |
| G8 | Grades accepted 1–12; v1 serves 8–12 | `routers/library.py` | Validate against the catalog | M2 |
| G9 | CI builds the installer but runs no tests | `.github/workflows/` | The new repository has CI from its first commit (10 §4) | M0 |
| G10 | qwen3.5 on Ollama loads its ~1 GB vision tower for text-only chat | EXP-qwen35-target-run §3 | Try a text-only build as part of D-1 | M0 |
| G11 | The launcher is a PowerShell script in a minimized console run with `-ExecutionPolicy Bypass`: nothing supervises the processes, orphans are possible, and it fails under Constrained Language Mode | `packaging/windows/launch.ps1`, `AITutor.cmd` | `AITutor.exe` (ADR-0009, 12) | M2–M4 |
| G12 | `textbook-ingest`'s README says overlap is 0 by default and its CLI defaults to 0, while the library and the app use 105 | `libs/textbook-ingest/README.md`, `cli.py:47` | Align both with the code | M0 |

### 5. Open decisions

| ID | Decision | Options | Decided by | Owner | Needed by |
|---|---|---|---|---|---|
| D-1 | Production chat model | qwen3.5:2b (current default; ~2.2 GiB on device; no cache reuse in today's layout, follow-ups 2.7× slower to first word; an exact replay reused it on the dev Mac, 05 §2), qwen2.5:1.5b (~1.0 GiB; reuses cache), text-only qwen3.5 | Memory fit (01 §5.2), groundedness, latency on the 20-question set | AI lead | End of M0 |
| D-2 | STT model | NeMo Canary-180M-Flash (selected; pending student-speech release evaluation), Whisper base.en, Moonshine base | Gates in 04 §5.3 | Speech/ML | Mid M1 |
| D-3 | Licences | espeak-ng (GPL-3.0), Indian_accent_60 (no licence), NCERT text redistribution | Legal | Management | Before pilot |
| D-4 | History on shared laptops | Keep 30 days with Clear history; add "new student" mode; keep none | Privacy review, teacher feedback | Product | M2 |
| D-5 | Keep students' original PDFs | Keep (allows re-ingest), discard (saves disk) | Disk budget | Product | M2 |
| D-6 | Minimum hardware | 4 cores + 8 GB only; also dual-core with a smaller model | Fleet survey, M0 baseline | Product + AI lead | End of M0 |
| D-7 | Skip the model when nothing is found | Canned reply; always ask the model | Latency against small-talk handling | Product | M1 |
| D-8 | Launcher language and code signing | Go (proposed in ADR-0009), C#/.NET, Python; the organisation's code-signing certificate | ADR-0009 review; certificate lead time is weeks | Packaging + management | Language by end of M0; certificate requested in M0 |
| D-10 | Students' questions to DeepSeek (stored in China) | Accept, and say so (the installer does, 16 Nov 2026); a provider that hosts DeepSeek's open models elsewhere; online answers off by default. With any of them: stop storing computer names, and keep IPs only as long as the limits need them | DPDP Act review, leadership | Leadership + legal | **Before release** (blocker) |
| D-11 | Supabase plan for the gateway project | Pro (never pauses; 2 M function calls a month); Free (pauses after a week of low activity, 500,000 calls a month) | ADR-0013, expected laptops and questions a day | Management | Before release |
| D-9 | Follow-up handling | None (v1 today: every question alone); search with and without the last turn's search and keep the closer result; replay earlier turns exactly as they went, so a cache-reusing model reads only the new message | Retrieval on exp004's pronoun threads and on topic switches, answer quality on a 1.5B model, follow-up first-word time on the reference laptop (05 §2) | AI lead | M1 |

### 6. Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R-1 | The full stack does not fit in the free memory of an 8 GB laptop | High | High | D-1, lazy speech loading, M0 baseline, memory release gate |
| R-2 | Speech work on the backend slows answers (CPU contention) | Medium | Medium | Thread budgets, governor, measured in M1 |
| R-3 | Equations in Class 11–12 STEM books extract badly | High | High | Dry run in M3 week 1; scope to conceptual answers if needed; fix in `textbook-ingest` |
| R-4 | A 1.5–2B model gets numericals wrong | High | Medium | Gold set reports numericals separately; UI wording sets expectations |
| R-5 | Licences or NCERT permission block distribution | Medium | High | D-3 started now; alternatives: another voice, a non-GPL phonemizer |
| R-6 | STT struggles with children's accents in noisy classrooms | Medium | High | Representative test set; headsets as an option; typed input always available |
| R-7 | Content updates grow to ~100 MB | Medium | Low | int8 vectors if evaluation allows; content is a separate layer |
| R-8 | A Chrome or Edge update changes app-window or audio behaviour | Low | Medium | Nightly end-to-end run on the reference laptop with the current browsers; Edge as fallback |
| R-9 | Much of the fleet is below the proposed minimum | Medium | High | D-6, fleet survey before the pilot |
| R-10 | A new executable is blocked by SmartScreen or antivirus on school laptops | Medium | High | Authenticode signing (D-8); submit `AITutor.exe` to Microsoft for analysis before the pilot; test on a school's standard image |
| R-12 | Online answers are switched off for everyone: the daily token limit for all laptops is used up, by real use or by abuse, or the gateway is paused | Medium | Medium | Ollama answers on its own; limits per laptop and per minute (T18); size the global limit to the budget; Supabase Pro (D-11) |
| R-11 | The ports are too generic, so engine features are lost, or leak engine details, so swaps stop being cheap | Medium | Medium | Capabilities and per-provider settings (14 §2); a second implementation of every port early (14 §10); ports change only when two providers need it |

## 12 · Launcher and process supervisor

> **Status:** Draft v0.1 · **Owner:** Packaging · **Last reviewed:** not yet · **Decision:** ADR-0009 (Proposed)

Every start of the AI Tutor goes through the launcher. It is the piece a student double-clicks,
and the piece that decides whether a school laptop ends up with a working tutor, a frozen one,
or 3 GB of orphaned processes. The POC's `packaging/windows/launch.ps1` was written quickly to
get the POC onto laptops. This document specifies its production replacement: **`AITutor.exe`, a
small signed native program that supervises the stack and lives in the system tray.**

> **Today.** `AITutor.exe` is not built yet. Test builds run an interim launcher,
> `packaging/installer/launcher/aitutor_launcher.py`, on the bundled `pythonw.exe` (08 §9.7). It
> covers the core of responsibilities 1, 4, 5, 6, 8 and 9 below: a machine-wide mutex, Ollama and
> tutor-api in a Job Object (Ollama started by its own code, not from `payload.json`), readiness
> with backoff, a per-start control token, one restart per child, and a graceful stop through
> `POST /internal/shutdown`. It has no updates, tray, idle shutdown or support bundle, and closing
> the window stops everything.

### 1. Responsibilities

| # | Responsibility | Today (`launch.ps1`) | Production (`AITutor.exe`) |
|---|---|---|---|
| 1 | Single instance | Per-session mutex | Machine-wide mutex; a second launch hands off to the running one |
| 2 | Pre-flight checks | Files exist | Files exist, payload manifest signature valid, ports free or held by our own stale process, free RAM reported |
| 3 | Apply updates | – | Verify, install, switch versions, roll back on failure (08 §5) |
| 4 | Start the runtime services (Ollama today) | `Start-Process` for Ollama, poll with `curl.exe` | Whatever services `payload.json` lists (14 §7), each a child in the Job Object, readiness with backoff, output into rotating logs. No engine-specific code. |
| 5 | Start the backend | Same | Same, plus a per-launch control token |
| 6 | Open the window | Chrome → Edge → default browser | Same order, unchanged flags (`--app`, profile "AI Tutor", extensions off) |
| 7 | Stay alive | A minimized PowerShell console | Tray icon with status and a menu |
| 8 | Supervise | Backend exit ends everything; Ollama not watched | Restart once, then report the problem in the tray |
| 9 | Shut down | Kill on exit, if the `finally` block runs | Graceful on Quit, Windows sign-out, shutdown, and idle; then the Job Object guarantees no orphans |
| 10 | Logs | Unbounded redirect files | Rotating JSON logs, a one-click support bundle |

### 2. Why `launch.ps1` cannot be the production launcher

| Finding | Where | What happens in a school |
|---|---|---|
| Started as `powershell.exe -ExecutionPolicy Bypass` through a `.cmd` shim | `AITutor.cmd:5` | Endpoint protection commonly flags execution-policy bypass, and schools that block PowerShell for students block the tutor |
| Single instance uses `New-Object System.Threading.Mutex` | `launch.ps1:114` | Where AppLocker or WDAC enforces script rules, PowerShell runs in Constrained Language Mode, which blocks creating most .NET types. The launcher then fails before it starts anything. |
| The mutex is `Local\` (per Windows session) | `launch.ps1:114` | Two Windows accounts signed in at once (fast user switching) start two stacks that fight over the ports and the database files in ProgramData |
| A minimized PowerShell console is the app's lifetime ("Close this window to stop the AI Tutor") | `launch.ps1:239-240` | A console sits in the taskbar. Closing it does not reliably run the cleanup in `finally`, so Ollama and the backend can keep running, holding 2–3 GiB and both ports. |
| Children started with `Start-Process` and not tied to the launcher | `launch.ps1:162, 215` | Kill the launcher and its children live on as orphans |
| No supervision | `launch.ps1:240` | A backend crash ends the app; an Ollama crash goes unnoticed until the next question fails |
| Readiness by polling `curl.exe`, fixed limits of 30 s (Ollama) and 90 s (backend) | `launch.ps1:136, 165, 225` | A slow laptop on battery times out; the student sees nothing while waiting |
| The chat model tag is hard-coded | `launch.ps1:193` | Duplicates `packaging/pins.json`; a model change needs a launcher edit |
| Site tuning through script parameters (`-TopK`, `-ContextChars`, …) | `launch.ps1:19-58` | Not validated, invisible in support bundles |
| Child output redirected to plain files | `launch.ps1:163, 217` | Logs grow without limit on a laptop that runs for months |
| No update handling, tray, idle shutdown or sign-out handling | – | The update and lifecycle design in 08 has nowhere to run |

None of this was wrong for a POC. It is the list of things a production launcher must do differently.

### 3. Process model

```mermaid
flowchart TB
  shortcut["Desktop or Start menu shortcut"] --> exe["AITutor.exe<br/>tray icon · supervisor<br/>runs as the signed-in user"]
  subgraph job["Windows Job Object · KILL_ON_JOB_CLOSE"]
    ollama["Runtime services from payload.json<br/>today: ollama.exe serve + runners"]
    backend["python.exe -m ai_tutor.api.serve"]
    worker["Ingest worker<br/>(child of the backend)"]
  end
  exe -- "creates, starts children in" --> job
  backend --> worker
  exe -. "opens, does not own" .-> window["Chrome or Edge<br/>--app window"]
  exe -- "/api/version" --> ollama
  exe -- "/health · /internal/activity · /internal/shutdown<br/>(control token)" --> backend
  window -- "UI and API, same origin" --> backend
```

- **The Job Object** is the core guarantee. Every process the launcher starts, and every process
  those start (llama-server runners, the ingest worker), belongs to it. When the launcher exits
  for any reason, including a crash or being killed in Task Manager, Windows terminates them all.
  No orphans, ever.
- **The browser is outside the job.** Chrome may already be running with the student's own
  windows, and the app window can join that browser process. The launcher never kills the
  browser. It learns whether the window is open from the backend (§7).
- **The launcher runs as the signed-in user, never elevated.** It writes only to ProgramData
  (granted at install) and its own log.

### 4. Lifecycle

```mermaid
stateDiagram-v2
  [*] --> SingleInstance
  SingleInstance --> Handoff: already running in this session
  SingleInstance --> OtherAccount: running in another Windows account
  Handoff --> [*]: running instance reopens the window
  OtherAccount --> [*]: message, sign out of the other account
  SingleInstance --> Preflight: we are the instance
  Preflight --> Failed: files missing, bad manifest,<br/>port held by another program
  Preflight --> Updating: package waiting in the inbox
  Preflight --> StartingServices: nothing to update
  Updating --> StartingServices: applied, or rejected and logged
  StartingServices --> StartingBackend: every service's health URL answers
  StartingServices --> Failed: a service not ready in its timeout
  StartingBackend --> Running: /health answers, window opened
  StartingBackend --> RollingBack: new app version unhealthy in 120 s
  RollingBack --> StartingBackend: previous version restored
  Running --> Restarting: a child exited unexpectedly
  Restarting --> Running: restarted and healthy
  Restarting --> Failed: second crash within 5 minutes
  Running --> Stopping: Quit, idle timeout, sign-out, shutdown
  Failed --> Stopping: student closes the message
  Stopping --> [*]: graceful stop, then the job closes
```

| Step | Rule |
|---|---|
| Single instance | Mutex `Global\AITutor.Launcher`. A second launch in the same session connects to the named pipe `\\.\pipe\AITutor.Launcher` and sends `open-window`, then exits. In another session it shows "AI Tutor is open in another Windows account." |
| Pre-flight | Check the files listed in `runtime\payload.json` exist and the manifest signature is valid (full hashes run only after install and update, because hashing 3 GB at every start is too slow). If port 8756 or 11435 is held by a process we started earlier (PID recorded in `state\launcher.json`), end it. If another program holds it, stop with a clear message. |
| Waiting | Poll readiness with backoff (100 ms doubling to 2 s). Each runtime service gets the timeout its description declares (60 s for Ollama); the backend's `/health` gets 120 s. The tray shows "Starting…" throughout. |
| Restart policy | One automatic restart per child, after 2 s. A second crash within 5 minutes stops the stack, turns the tray icon to a warning, and offers "Collect logs for support". |
| Idle shutdown | Every 60 s ask `/internal/activity`. When no window has been open and no request has arrived for `IDLE_SHUTDOWN_MINUTES` (30), and no turn or ingestion job is running, stop. |
| Sign-out and shutdown | Handle `WM_QUERYENDSESSION` / `WM_ENDSESSION`: run the graceful stop within the time Windows allows. |

#### Graceful stop

```mermaid
sequenceDiagram
  participant L as AITutor.exe
  participant B as tutor-api
  participant O as Ollama
  L->>B: POST /internal/shutdown (token)
  B->>B: refuse new turns, cancel the running turn
  B->>B: pause ingestion, mark the job interrupted
  B->>B: checkpoint WAL, close databases
  B-->>L: 202, process exits
  L->>L: wait up to 10 s for the backend to exit
  L->>L: close the Job Object: Ollama and anything left are terminated
  L->>L: remove state\launcher.json, flush logs
```

As built (`api/routes/internal.py`, `api/serve.py`), `POST /internal/shutdown` logs
`app.stopping`, answers 202 and tells uvicorn to exit. uvicorn gives open requests 5 s, then the
lifespan closes the speech service and the databases. A running turn is not cancelled first, and
ingestion is not paused, yet. The library and job stores empty their WAL after every write anyway,
so a backend killed after the 10 s leaves no `-wal` file behind (08 §9.6).

### 5. Configuration

The launcher reads three files and passes everything to the children as environment variables,
as the POC already does (pydantic-settings ranks environment variables above everything else).

| File | Written by | Contents |
|---|---|---|
| `runtime\payload.json` | `backend/tools/payload`, signed | Versions of Python, the engines and every model; the active profile; the runtime services to start, as their providers describe them (14 §7); the minimum app version. **Replaces the hard-coded model tag and the Ollama-specific start code.** |
| `config\device.json` | Installer | Site id, update channel, update public key |
| `config\site.json` (optional) | IT, per site | Profile values a site may change, from an allow-list with ranges (for example `knowledge_base.k` 1–3, `context.budget_chars` 400–2,000), passed to the backend as `AITUTOR__…` overrides. Values outside the list or range are ignored and logged. **Replaces the script parameters.** |

Environment for the **Ollama** service in the reference profile, generated by the `ollama`
LLM provider's `runtime_services()` and carried over from `launch.ps1`: `OLLAMA_HOST=127.0.0.1:11435`,
`OLLAMA_MODELS`, `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_MAX_LOADED_MODELS=2`, `OLLAMA_NUM_PARALLEL=1`,
`OLLAMA_NOPRUNE=1`, `OLLAMA_ORIGINS=` (empty), `HOME=state\ollama-home`.

Environment set for the **backend**: the process settings in 02 §8 (`AITUTOR_PROFILE`, the
directory variables, `BIND_HOST`, `BIND_PORT`, `PACKAGED=true`, `AITUTOR_CONTROL_TOKEN`),
`CORS_ORIGINS=` (empty), `WEB_DIR`, `PYTHONUTF8=1`, `PYTHONDONTWRITEBYTECODE=1`, and the site's
allowed overrides as `AITUTOR__…` variables.

### 6. Tray

| Element | Behaviour |
|---|---|
| Icon | Normal when ready; animated while starting or updating; warning badge on a problem |
| Click | Opens the tutor window (or brings it forward) |
| Status line | "Ready", "Starting…", "Updating…", "Adding a book…", or the problem in one sentence |
| Menu | Open AI Tutor · Restart AI Tutor · Collect logs for support · Quit AI Tutor |
| Notifications | Only for problems and finished updates; never during a lesson for routine events |

### 7. Control channel between launcher and backend

The launcher needs a little more from the backend than the UI does. These routes are not part of
the public API and never appear in the UI.

| Route | Purpose |
|---|---|
| `GET /internal/activity` | `{window_open, last_request_at, turn_active, job_active}` for idle shutdown and the tray status. Not built yet. |
| `POST /internal/shutdown` | Graceful stop (§4). Built, and used by the interim launcher. |

- Every call carries `Authorization: Bearer <AITUTOR_CONTROL_TOKEN>`, a random 256-bit token the
  launcher generates at each start and passes only through the backend's environment. Without
  it, the routes answer 404. A web page cannot learn the token.
- **Window presence** comes from the UI: while the window is open, it keeps one stream open on
  `GET /api/v1/system/events` (03 §2). The backend counts open streams. The same stream pushes
  `readiness.changed`, so the UI no longer polls `/ready` every second.

### 8. Logs and support

- `logs\launcher.log`: JSON lines, rotated at 5 MB × 5.
- Ollama and backend standard output and error are read through pipes by the launcher and
  written to `logs\ollama.log` and `logs\backend.stdio.log`, rotated the same way. This fixes the
  unbounded redirect files.
- **Collect logs for support** (tray menu, or `AITutor.exe --collect-logs`) replaces
  `collect-logs.ps1`: it zips the logs, versions and machine facts to the desktop and never
  includes `state\` (09 §4).
- Command-line flags for support and testing: `--no-browser`, `--status`, `--quit`,
  `--collect-logs`.

### 9. Implementation

**Language: Go** (proposed in ADR-0009, to be confirmed by the team).

| Need | How Go meets it |
|---|---|
| One file, no runtime to install | A static `.exe` of a few MB |
| Windows process control | Job Objects, mutexes and named pipes through `golang.org/x/sys/windows` and `github.com/Microsoft/go-winio` |
| Tray | `fyne.io/systray` (Apache-2.0) |
| Signature checks | Standard library `crypto/ed25519`; `archive/zip` for packages |
| Logs | Standard library `log/slog` (JSON); `gopkg.in/natefinch/lumberjack.v2` (MIT) for rotation |
| Build | Cross-compiles for Windows from the Linux CI runners; signed in the release job |

Ollama, which the product already ships, is itself a Go program, so the toolchain is not new to
the payload.

```text
launcher/
├── go.mod
├── cmd/aitutor/main.go          flags, wiring
└── internal/
    ├── instance/                mutex, named pipe, hand-off
    ├── preflight/               files, manifest signature, ports, RAM
    ├── update/                  verify, extract, switch, roll back (08 §5)
    ├── supervisor/              Job Object, child processes, readiness, restart policy, graceful stop
    ├── config/                  payload.json, device.json, site.json (allow-list)
    ├── browser/                 find Chrome or Edge, open the app window
    ├── tray/                    icon, menu, status
    └── logs/                    rotation, support bundle
```

**Code signing.** `AITutor.exe` must be Authenticode-signed with the organisation's code-signing
certificate. Unsigned new executables trigger SmartScreen and antivirus heuristics, and Go
binaries are sometimes flagged when unsigned. Getting a certificate takes weeks, so it starts in
M0 (D-8).

### 10. Tests

| Level | What |
|---|---|
| Unit (Go, any OS) | Update verification, switch and rollback against temporary folders and test keys; `site.json` allow-list; restart policy with a fake clock; port-owner decisions |
| Integration (Windows CI runner) | With stand-in `ollama.exe` and backend programs: start, readiness, crash and restart, second-crash stop, Quit, second-instance hand-off, and **no surviving child processes after the launcher is killed** |
| Release matrix (VM, manual) | Standard user; AppLocker default rules; PowerShell in Constrained Language Mode (to prove nothing depends on PowerShell); two Windows accounts signed in; sign-out during an answer; power cut during an update (the previous version must start) |

### 11. Migration

1. M2: build `AITutor.exe` alongside `launch.ps1`. Developers and the benchmark keep using the
   script.
2. M4: once the release matrix passes, the installer's shortcuts point to `bin\AITutor.exe`, and
   `AITutor.cmd` and `launch.ps1` leave the payload. The script stays in `scripts/` for development.
3. Install-time scripts (`install.ps1`, the MSI's `setup-actions.ps1`) run elevated by IT, so
   they are not part of the student's start. They hit the same Constrained Language Mode problem
   on locked-down machines, though: `install.ps1` creates shortcuts with `New-Object -ComObject`.
   Moving those actions into the MSI is a follow-up (11 §3).

## 13 · textbook-ingest library

> **Status:** Draft v0.1 · **Owner:** Content and ingestion · **Last reviewed:** not yet

`backend/libs/textbook-ingest` (in the POC: `libs/textbook-ingest`) turns a school textbook PDF into
clean, chunkable text. It is the only
code in the product that reads a PDF. Both the student upload pipeline on the laptop (05 §4) and
the curated corpus build on the build machine (05 §6) go through it, so a book chunks the same way
wherever it is ingested.

### 1. Why a separate library

The POC first cleaned PDFs with rules inside the backend (`app/services/rag/pdf_text.py`,
`chunking.py`, `quality.py`). Run over eight textbooks from two publishers (MSCERT and NCERT,
Classes 1–10), those rules broke on every book that was not the one they were tuned on. The
finding that shaped the library:

> The rules that generalised were the **structural** ones: column measure, exercise density,
> blank runs. The rules that broke were every regex that encoded one publisher's vocabulary or
> typography.

So the library **learns each book's surface patterns at ingest time** (its running headers,
section labels, caption style, bullet character) and hard-codes only structure. Keeping it a
separate package with no knowledge of the app means it can be tested on real book text in
isolation, measured book by book, and reused by the corpus build.

### 2. Where it sits

```mermaid
flowchart LR
  up["Student upload<br/>tutor-api"] --> worker["Ingest worker process<br/>(ADR-0007)"]
  build["Corpus build<br/>backend/tools/corpus-builder"] --> port
  worker --> port["DocumentParser port<br/>(ingestion component)"]
  port --> provider["ingestion/providers/textbook_ingest<br/>settings from the profile · error mapping"]
  provider --> lib["backend/libs/textbook-ingest<br/>ingest(sources, options)"]
  lib --> result["IngestResult<br/>chunks · warnings · stats · skipped"]
  result --> index["Embed and index<br/>through the KnowledgeBase port"]
```

**Boundary rules**

- The library knows nothing about grades, subjects, databases, embeddings or the API. It takes
  PDF bytes and options, and returns text, structure and a report.
- The app reaches it only through the `DocumentParser` port, implemented by
  `ai_tutor/ingestion/providers/textbook_ingest/`. That provider builds `IngestOptions` from the profile's
  `[document_parser]` section, calls the library, and maps its errors and warnings to tutor errors
  (§8). Another parser can replace it by implementing the same port (14 §9).
- On a laptop it runs only inside the ingest worker process, never in the API process.

### 3. Package facts

| | |
|---|---|
| Location | `backend/libs/textbook-ingest/` in the new repository (POC: `libs/textbook-ingest/`); source in `src/textbook_ingest/` |
| Package and version | `textbook-ingest` 0.1.0 (`pyproject.toml`, `__version__`) |
| Python | ≥ 3.9 (the product ships 3.12) |
| Runtime dependencies | None. The `[pdf]` extra adds `pypdf >=5,<7` for reading PDFs. |
| Install | A member of the backend's uv workspace: `uv sync` installs it. In the POC, `pip install -e "libs/textbook-ingest[pdf]"`, which the backend's `requirements.txt` already does. |
| Command line | `textbook-ingest` (§7) |
| Tests | 79 test cases in its `tests/` folder, each a real string from a real book |
| Licence field | "Proprietary" (`pyproject.toml`) |

### 4. Pipeline stages

```mermaid
flowchart LR
  s0["S0 extract<br/>pypdf, one source<br/>at a time"] --> s1["S1 fidelity<br/>ok · repair · reject"]
  s1 --> s2["S2 repair<br/>broken words,<br/>drop caps"]
  s2 --> s3["S3 profile<br/>learn this book's<br/>furniture"]
  s3 --> s4["S4 strip<br/>headers, page numbers,<br/>fused furniture"]
  s4 --> s5["S5 reflow<br/>rebuild paragraphs"]
  s5 --> s6["S6 matter<br/>drop cover, contents,<br/>glossary"]
  s6 --> s7["S7 apparatus<br/>drop exercises<br/>and activities"]
  s7 --> s8["S8 chunk<br/>~700 chars,<br/>tables separate"]
```

The order is deliberate (`pipeline.py` docstring): the profile is learned after repair, so a
header split by a stray space ("S CIENCE58") does not become a second template, and before strip
and reflow, which both use what it learned.

| Stage | Module | What it handles | Evidence behind it |
|---|---|---|---|
| S0 extract | `extract.py` | Reads each source PDF. A source that fails is skipped and reported, not fatal. An encrypted PDF is tried with an empty password (the common "no printing" lock); a real password fails that source. | – |
| S1 fidelity | `fidelity.py` | Decides whether the text is usable: `ok`, `repair` (a mechanical defect such as a font that renders spaces as a glyph), or `reject` (a scan, or fonts with no Unicode map) | NCERT Class 1 Math-Magic extracted 3,054 white squares for spaces and 1,612 raw glyph ids, and the old check let it through as 147 chunks of noise |
| S2 repair | `repair.py` | Rejoins words a stray space broke ("natur e"), drop caps, display type extracted twice, reversed figure text | NCERT Class 9 Science had 16.1 broken words per 1,000 against 1.0 for MSCERT |
| S3 profile | `profile.py` | Learns running-header templates (with the page number normalised out, counted over the span each template occupies), section labels, caption style, bullet token, vocabulary | NCERT fuses headers to page numbers (`SCIENCE58`), so identical-line counting found nothing |
| S4 strip | `strip.py` | Removes the learned furniture, including a header fused into the first sentence. Recovers printed page numbers from headers and fills gaps from neighbouring pages, for citations. | – |
| S5 reflow | `reflow.py`, `structure.py` | Rebuilds paragraphs from the PDF's hard line breaks; classifies lines as heading, caption, list item, table row or prose | – |
| S6 matter | `matter.py` | Drops cover, credits, contents and glossary pages | 9 % of the shipped MSCERT corpus came from them, and none could answer a question |
| S7 apparatus | `apparatus.py` | Drops exercises, activity boxes and fill-in-the-blanks; marks a page as an exercise page by density | Exercises are *about* the topic, so they embed close to questions and crowd out explanations |
| S8 chunk | `chunking.py` | Paragraph-aligned chunks of about 700 characters; tables kept as separate chunks (`kind = table`); overlap applied | Overlap 0 split a whole definition across two chunks (Class 6 "shadow") |

### 5. Public API

```python
from textbook_ingest import (
    ingest, ingest_paths, ingest_dir,             # entry points
    IngestOptions, IngestResult, Source, Chunk,   # inputs and outputs
    BookProfile, Page, Warning_,
    TextbookIngestError, ExtractionError, UnusableBook,
)

result: IngestResult = ingest([Source(name="jesc101.pdf", data=pdf_bytes)], IngestOptions())
result = ingest_paths(["jesc101.pdf", "jesc102.pdf"], options)   # chapter PDFs, in reading order
result = ingest_dir("data/PDF NCERT/Class10-Science", options)    # every PDF in a folder
```

| Type | Fields the app uses |
|---|---|
| `Source` | `name`, `data` (PDF bytes). One per file; a book can be several chapter PDFs. |
| `IngestResult` | `chunks`, `warnings`, `skipped` (sources that could not be read), `stats`, `profile`, `pages` |
| `Chunk` | `ordinal`, `text`, `heading`, `page_start`, `page_end` (printed page numbers when found), `source`, `kind` (`prose`, `table`, `summary`), `embedding_text(breadcrumb=None)` |
| `Warning_` | `code`, `detail`, `source` |
| `BookProfile` | What was learned: `furniture`, `labels`, `caption_style`, `bullets`, `space_substitute`, `vocabulary`; `as_dict()` for reports |

`result.stats` reports `pages`, `body_pages`, `paragraphs`, `chunks`, `chunks_per_page`,
`distinct_headings`, `table_chunks`, `exercise_pages`, `sources`, `skipped_sources`, plus the
`fidelity` and `profile` details. The corpus build writes these into its ingestion report
(05 §6.3).

`Chunk.embedding_text(breadcrumb)` returns the text to embed. The provider passes **no breadcrumb**:
prefixing class, subject and heading was measured to add wrong vocabulary to 47 % of chunks and
right vocabulary to 43 %. (The POC's `RAG_EMBED_BREADCRUMB` defaulted to false; the new
repository drops the switch.)

### 6. Options

| Option | Library default | Profile key (value) | Notes |
|---|---|---|---|
| `chunk_chars` | 700 | `document_parser.chunk_chars` (700) | Target chunk size |
| `overlap_chars` | 105 | `document_parser.overlap_chars` (105) | See §10 about the README and CLI |
| `filter_apparatus` | True | `document_parser.filter_apparatus` (true) | Drop exercises and activities |
| `exercise_page_ratio` | 0.40 | `document_parser.exercise_page_ratio` (0.40) | Share of exercise items that marks a page as an exercise page |
| `repair_text` | True | default | |
| `enforce_fidelity` | True | default | Never turn off for student uploads |
| `drop_matter` | True | default | Off only for a book that is itself reference material |
| `profile` | None (learned) | default | A hand-made profile can override detection for one stubborn book in the curated catalog |

The provider builds the options from the profile's `[document_parser]` section. The device
worker and the corpus builder load the same provider with the same section, and the options and
the library version are stamped into the index manifest (`parser_id`, `parser_options`, 14 §8), so
it is always known what built a corpus.

### 7. Command line (content team)

```bash
textbook-ingest book.pdf --profile-only                   # what the library learned; no chunks
textbook-ingest "Class10-Science/" --chunks 5             # first 5 chunks of a chapter folder
textbook-ingest book.pdf --overlap 105 --json out.json    # all chunks and stats, as the app would make them
```

Flags: `--profile-only`, `--chunks N`, `--json FILE`, `--chunk-chars`, `--overlap`, `--no-filter`,
`--no-repair`, `--force` (ingest even if fidelity rejects the book).

**Pass `--overlap 105` until §10 is fixed.** The CLI defaults to 0, so a dry run without it does
not match what the app ingests.

### 8. Errors and how the app maps them

| Library raises | `code` | Student-facing result (03 §5) |
|---|---|---|
| `UnusableBook` | `no_text_layer` | Job fails with `BOOK_UNREADABLE`, hint: this looks like a scan |
| `UnusableBook` | `unmapped_fonts` | `BOOK_UNREADABLE`, hint: the text can't be read, try another copy |
| `UnusableBook` | `empty`, `no_pages` | `BOOK_UNREADABLE`. For a one-file upload, show the skipped source's own reason (below). |
| `UnusableBook` | `no_chunks` | `BOOK_UNREADABLE`, hint: an image-only scan, or entirely exercises |
| `ExtractionError` for one source of several (reported as warning `source_skipped`, file listed in `result.skipped`) | – | Book still ingests; the book card shows `CHAPTER_SKIPPED` with the file name |
| A `Warning_` with code `fidelity`, `page_unreadable` | – | Kept in the book's `warnings_json`; shown on the book card when it affects content |

**One-file uploads need care.** A student's upload is a single source. If that file is
password-protected, the library records it in `result.skipped` with the reason
("password-protected; remove the password and try again"), then raises `UnusableBook(no_pages)`
with a generic hint. The provider must surface the skipped source's reason instead, or the student
is told to "check the file is a PDF" about a locked PDF.

The library's `UnusableBook.hint` texts are written for a technical reader. The provider maps each
`code` to the student-facing wording in 05 §4.4 and keeps the library's detail in the log.

### 9. Quality and measurement

| Check | What it guards | When |
|---|---|---|
| Unit tests (79) | Each case is a real string from a real book, named in the test, so a reintroduced defect fails here rather than in a groundedness run weeks later | Every PR (CI) |
| `backend/tools/evals/ingest_comparison.py` (POC: `scripts/eval/`) | Over all eight books: furniture caught, distinct headings, exercise pages, broken words per 1,000, and **gold answer phrases** (hard gate: a filter that deletes a gold answer is a regression whatever else improved) | Every PR that changes the library |
| Corpus gates (10 §6) | Retrieval hit rate and groundedness on the CBSE gold sets | Every corpus release |

Result of the switch to the library: re-ingesting the Class 6 book and re-running the
groundedness set gave 97 % of claims supported (38 of 39) and zero contradictions over 12 turns
(`docs/groundedness/results/groundedness-v6-stem-fix-1f0e085e.md`, qwen2.5:1.5b).

**Changing the library** needs, in one PR: tests for the new case, the comparison report with no
lost gold phrases, and a version bump. A change that alters chunks bumps the minor version, and
the next content release rebuilds the curated corpus with it. Student books keep the version they
were ingested with until re-ingested (D-5).

### 10. Known gaps and the CBSE 8–12 work

| Gap | Detail | Action |
|---|---|---|
| Overlap default disagrees across code, README and CLI | `IngestOptions.overlap_chars` is 105, restored after measuring gold quotes. The README still says overlap is 0 by default, and the CLI's `--overlap` defaults to 0. | Fix the README and the CLI default (M0). Until then pass `--overlap 105`. |
| Not yet run on Class 11–12 books | Built and measured on Classes 1–10. Senior secondary Physics, Chemistry and Mathematics carry dense equations, chemical structures and tables. | `--profile-only` and `--json` dry runs on every Phase A book in M3 week 1 (05 §6.4) |
| Equations | Equation fonts may extract as glyph ids or vanish. Today fidelity judges the whole book, so equation-heavy pages inside a readable book pass silently. | Add page-level detection (low letter ratio, glyph ids) and a warning, or a chunk `kind = equation`, so equations are never silently garbled |
| Tables | Kept as separate chunks, but row text is flattened | Measure on CBSE books; consider row-by-row serialization if retrieval suffers |
| Scans | Out of scope: no OCR. `no_text_layer` tells the student to OCR the file. | Revisit only if pilot schools mostly have scanned books |
| Large books | Time and peak memory for a 600-page book are not measured | Measure in M2 with the worker (05 §4.5) |
| Exercise formats | Detection was tuned on Class 1–10 exercise styles | Add CBSE senior-secondary exercise and "additional exercises" samples to the tests during M3 |

## 14 · Modularity: ports, providers and profiles

> **Status:** Draft v0.1 · **Owner:** Architecture · **Last reviewed:** not yet · **Decision:** ADR-0010 (Proposed)

The team expects to change engines: the POC alone tried three chat models, two embedding models
and two speech stacks in a month. This document defines how the production code is split so that
**swapping the LLM engine, the model, or any part of RAG is one new folder inside the component
that owns it, plus one configuration change**. The other components, the API, the UI and the
launcher do not change. 07 shows where these folders sit.

### 1. The rule

**The product depends on capabilities, never on engines.**

```mermaid
flowchart LR
  subgraph core["Components' ports and workflows · standard library only"]
    usecases["Workflows<br/>tutor: turns, sessions<br/>ingestion: jobs, worker<br/>speech: SpeechService"]
    ports["Ports, each in its component's ports.py<br/>llm: ChatModel · EmbeddingModel<br/>rag: KnowledgeBase · VectorIndex<br/>ingestion: DocumentParser<br/>speech: SpeechToText · TextToSpeech<br/>storage: repositories"]
    usecases --> ports
  end
  subgraph providers["providers/ · one folder per engine, inside its component"]
    p1["llm/providers/ollama"]
    p2["rag/providers/sqlite_vec"]
    p3["ingestion/providers/textbook_ingest"]
    p4["speech/providers/sherpa"]
    p5["storage/providers/sqlite"]
  end
  p1 -. implements .-> ports
  p2 -. implements .-> ports
  p3 -. implements .-> ports
  p4 -. implements .-> ports
  p5 -. implements .-> ports
  profile[["backend/profiles/reference-8gb.toml"]] --> root["Composition root<br/>builds the services"]
  root -- "loads providers by name" --> providers
  root --> usecases
```

| Term | Meaning |
|---|---|
| **Component** | A folder under `backend/src/ai_tutor/` for one major part of the product: tutor, rag, ingestion, llm, speech, storage. It owns its ports, its workflow, its providers, its kits and its tests (07 §2). |
| **Port** | A Python `Protocol` in a component's `ports.py` describing one capability ("stream a reply", "search vectors"), using only that component's types and those in `common` |
| **Provider** | A folder in a component's `providers/` that implements one or more of its ports for one engine (`llm/providers/ollama` implements `ChatModel` and `EmbeddingModel`) |
| **Profile** | A TOML file that names the provider for each port and gives its settings. One profile per deployment target. |
| **Composition root** | The one function that reads the profile, loads providers by name and builds the services. No other code knows which providers exist. |
| **Capability** | A fact a provider declares about itself, such as "reuses the prompt cache". Workflows branch on capabilities, never on provider names. |
| **Conformance kit** | A test suite in the owning component's `testing/` package that every provider of a port must pass. It is what makes a swap safe. |
| **Runtime service** | A separate process an engine needs (Ollama today), declared by its provider and started by the launcher |

### 2. Rules for every port

1. **Only component and `common` types cross a port.** No `httpx` responses, `pypdf` objects, `sqlite3` rows or
   `sherpa_onnx` types in a signature. Engine types stay inside the provider.
2. **Only tutor errors (`common/errors.py`) leave a provider:** `ModelUnavailable`, `ModelTimeout`, `IndexUnavailable`,
   `UnreadableDocument(code, detail, hint)`, `SpeechUnavailable`. The API maps those to the codes
   in 03 §5. A provider never invents an HTTP status.
3. **Branch on capabilities, not names.** `if model.capabilities.prefix_cache_reuse:` is fine;
   `if provider == "ollama":` fails code review.
4. **Timings are normalized.** Every `ChatModel` returns a `UsageReport` (prompt and completion
   tokens, and prefill, generation and load time when the engine reports them), so the turn CSVs
   keep their columns whatever the engine.
5. **Streaming and cancellation are part of the contract.** Closing a stream must stop the engine's
   work within a second. The conformance kit checks it.
6. **Blocking providers say so.** A provider whose calls block (sherpa-onnx, SQLite) declares
   `blocking = True`, and the workflow runs it on worker threads (02 §6). Async providers run on
   the event loop.
7. **Escape hatch, not a leak.** A provider may accept engine-specific options from its own profile
   section (Ollama's `num_ctx`, `keep_alive`). Those never appear outside the provider.

### 3. Port catalogue

| Port | Purpose | Component | First provider |
|---|---|---|---|
| `ChatModel` | Stream a reply to chat messages; warm up; report health and capabilities | `llm` | `ollama` |
| `EmbeddingModel` | Vectors for query or document text | `llm` | `ollama` |
| `KnowledgeBase` | Add and remove books, list them, retrieve passages for a question. **Swap the whole RAG here.** | `rag` | `composed` (§4) |
| `VectorIndex` | Store and search vectors with grade and subject filters | `rag` | `sqlite_vec` |
| `LexicalIndex` | Keyword search, for hybrid retrieval | `rag` | none yet |
| `Reranker` | Reorder candidate passages | `rag` | none yet |
| `DocumentParser` | PDF files to chunks with pages, headings and warnings | `ingestion` | `textbook_ingest` |
| `SpeechToText` | Audio stream or clip to transcript (voice activity detection inside) | `speech` | `sherpa` |
| `TextToSpeech` | Sentence to audio; list voices | `speech` | `sherpa` |
| `SessionRepository`, `TurnRepository`, `JobRepository` | Persist state | `storage` | `sqlite` |

The shapes below are the starting point for M0. Final signatures land with the conformance kits.

```python
# ai_tutor/llm/ports.py
@dataclass(frozen=True)
class ChatCapabilities:
    streaming: bool
    prefix_cache_reuse: bool         # can skip re-reading an unchanged prompt prefix
    max_context_tokens: int
    reports_prefill_timing: bool

@dataclass(frozen=True)
class UsageReport:
    prompt_tokens: int
    completion_tokens: int
    prefill_ms: int | None           # None when the engine does not report it
    generation_ms: int | None
    load_ms: int | None

class ChatModel(Protocol):
    id: str                          # "ollama:qwen2.5:1.5b", recorded with every turn
    capabilities: ChatCapabilities
    async def warm(self) -> None: ...
    async def health(self) -> ComponentHealth: ...
    def stream(self, request: ChatRequest) -> AsyncIterator[ChatEvent]: ...
        # yields TextDelta(text) ..., then exactly one Completed(usage, finish_reason);
        # aclose() cancels the generation

class EmbeddingModel(Protocol):
    id: str                          # "ollama:nomic-embed-text@<digest>", stamped into every index
    dims: int
    async def embed(self, texts: Sequence[str], role: Literal["query", "document"]) -> list[Vector]: ...
```

```python
# ai_tutor/rag/ports.py
class KnowledgeBase(Protocol):
    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult: ...   # passages, citations, timings
    async def add_book(self, book: ParsedBook, meta: BookMeta, progress: Progress) -> BookRef: ...
    async def remove_book(self, book_id: str) -> None: ...
    def books(self, where: BookFilter) -> list[BookRef]: ...
    def manifest(self) -> IndexManifest: ...       # what built the index (§8)

class VectorIndex(Protocol):
    def upsert(self, book: BookMeta, rows: Sequence[tuple[Chunk, Vector]]) -> None: ...
    def activate(self, book_id: str) -> None: ...  # searchable only after this
    def delete(self, book_id: str) -> None: ...
    def search(self, vector: Vector, where: SearchFilters, k: int) -> list[IndexHit]: ...
    def iter_chunks(self, book_id: str) -> Iterator[Chunk]: ...   # lets any index migrate to another
    def manifest(self) -> IndexManifest: ...

# ai_tutor/ingestion/ports.py
class DocumentParser(Protocol):
    id: str                          # "textbook-ingest:0.1.0"
    def parse(self, sources: Sequence[SourceFile]) -> ParsedBook: ...  # raises UnreadableDocument
```

`SpeechToText`, `TextToSpeech` and the repositories follow the same pattern; their behaviour is
specified in 04 and 06.

### 4. RAG swaps at two levels

```mermaid
flowchart TB
  turn["TurnService"] --> kb["KnowledgeBase port"]
  ingest["IngestionService"] --> parser["DocumentParser port"]
  ingest --> kb
  kb -. "default provider" .-> composed
  subgraph composed["ComposedKnowledgeBase · rag/providers/composed · strategy chosen in the profile"]
    qb["Query text"] --> emb["EmbeddingModel port"]
    emb --> vi["VectorIndex port<br/>curated + student"]
    qb -. "hybrid strategy" .-> lex["LexicalIndex port"]
    vi --> merge["Merge · distance cut-off"]
    lex -.-> merge
    merge -. "if configured" .-> rr["Reranker port"]
  end
  kb -. "or any provider that implements it whole" .-> other["Another RAG approach<br/>rag/providers/(new folder)"]
  turn --> ctx["Context building (tutor component)<br/>shorten · budget · format excerpts"]
```

- **Swap a part** (embedder, index, add keyword search or a reranker): change the provider or the
  `strategy` in the profile. `ComposedKnowledgeBase` uses only the fine-grained ports, so its
  merge and cut-off logic is written once.
- **Swap the whole approach**: add a folder in `rag/providers/` that implements `KnowledgeBase`
  directly. The turn and ingestion services only ever call `KnowledgeBase`, so nothing outside
  `rag/` changes. A rewrite of the whole component is the same: everything under `rag/` may change
  except `ports.py`, and the kits in `rag/testing/` prove the result is a drop-in.
- **Context building stays in the tutor component whatever the RAG.** Shortening passages, the character budget
  and the excerpt format are part of the prompt's contract (05 §3), measured for latency, and
  apply to whatever passages come back.

### 5. Profiles

A profile is TOML, so `common` can read it with the standard library (`tomllib`). It names a
provider for every port and gives that provider's settings. This is the profile for the reference
laptop, carrying the POC's measured values:

```toml
# backend/profiles/reference-8gb.toml
profile = "reference-8gb"

[chat_model]
provider   = "ollama"
host       = "http://127.0.0.1:11435"
model      = "qwen2.5:1.5b"          # D-1
num_ctx    = 4096
keep_alive = "-1"

[generation]
temperature = 0.3
max_tokens  = 400

[embedding_model]
provider        = "ollama"
host            = "http://127.0.0.1:11435"
model           = "nomic-embed-text"
query_prefix    = "search_query: "
document_prefix = "search_document: "

[knowledge_base]
provider     = "composed"
strategy     = "dense"                # dense | hybrid
k            = 2
max_distance = 0.42

[knowledge_base.vector_index]
provider     = "sqlite-vec"
curated_path = "{content}/current/library.db"
student_path = "{state}/user-library.db"

[context]
passage_max_chars = 600
budget_chars      = 1000

[prompts]
template_set = "poc-v1"               # data files in ai_tutor/tutor/templates/

[document_parser]
provider            = "textbook-ingest"
chunk_chars         = 700
overlap_chars       = 105
filter_apparatus    = true
exercise_page_ratio = 0.40

[speech_to_text]
provider           = "sherpa"
model              = "whisper-base.en-int8"
threads            = 2
vad_min_silence_ms = 700
max_utterance_s    = 30
preload            = true

[text_to_speech]
provider     = "sherpa"               # Piper voices run on sherpa-onnx
voice        = "en_IN-indian_accent_60"
threads      = 1
length_scale = 1.2
preload      = true

[ingestion]
max_upload_mb = 80
max_pages     = 600
timeout_s     = 900

[storage]
provider               = "sqlite"
path                   = "{state}/state.db"
history_retention_days = 30
```

Rules:

- **One profile per deployment target** (`reference-8gb.toml`, `dev.toml`, `test.toml` with fakes
  only). An A/B experiment is two profiles, not a code branch.
- **Each provider validates its own section** at startup and fails with the exact key path
  (`knowledge_base.vector_index.curated_path: file not found`). Unknown keys are errors.
- **Placeholders** `{content}`, `{state}`, `{models}` are filled from the paths the launcher passes.
- **Overrides** come from environment variables named after the key path
  (`AITUTOR__CHAT_MODEL__MODEL=qwen3.5:2b`). Packaged builds accept only the keys the launcher's site
  allow-list permits (12 §5).
- **The profile id travels with the data:** it appears in `/api/v1/system/info`, in a `profile`
  column at the end of each turn CSV row, and in every index manifest.
- **Prompt templates are data** (`ai_tutor/tutor/templates/<set>/system.txt` and
  `context.txt`), selected by `template_set`. A model that needs different wording gets a new
  template set and a profile line, not a code change. `tutor/tests/test_prompts.py` builds every
  set.

### 6. Registry and composition root

The registry finds a provider by folder. The profile section says which component owns the port,
and the provider name says which folder in that component's `providers/` to load. Adding a
provider therefore edits no central list. The registry (`ai_tutor/common/registry.py`) imports
providers by name and never imports a component itself. That lets `composition` use it to build
the services, and lets the ingest worker process use it to load its parser (05 §4.3).

| Profile section | Port | Looked up in | Factory |
|---|---|---|---|
| `chat_model` | `ChatModel` | `ai_tutor.llm.providers.<name>` | `create_chat_model` |
| `embedding_model` | `EmbeddingModel` | `ai_tutor.llm.providers.<name>` | `create_embedding_model` |
| `knowledge_base` | `KnowledgeBase` | `ai_tutor.rag.providers.<name>` | `create_knowledge_base` |
| `knowledge_base.vector_index` | `VectorIndex` | `ai_tutor.rag.providers.<name>` | `create_vector_index` |
| `knowledge_base.lexical_index`, `knowledge_base.reranker` | `LexicalIndex`, `Reranker` | `ai_tutor.rag.providers.<name>` | `create_lexical_index`, `create_reranker` |
| `document_parser` | `DocumentParser` | `ai_tutor.ingestion.providers.<name>` | `create_document_parser` |
| `speech_to_text` | `SpeechToText` | `ai_tutor.speech.providers.<name>` | `create_speech_to_text` |
| `text_to_speech` | `TextToSpeech` | `ai_tutor.speech.providers.<name>` | `create_text_to_speech` |
| `storage` | The repositories | `ai_tutor.storage.providers.<name>` | `create_repositories` |

A hyphen in the name becomes an underscore (`sqlite-vec` → `sqlite_vec`). A provider whose engine
runs as its own process also exports `runtime_services` (§7).

```python
# ai_tutor/llm/providers/ollama/__init__.py
from .chat import create_chat_model
from .embeddings import create_embedding_model
from .runtime import runtime_services

# every factory has this shape (ai_tutor/common/providers.py)
def create_chat_model(settings: Mapping[str, Any], ctx: ProviderContext) -> ChatModel: ...
```

A provider shipped outside this repository registers the same factory under the entry-point group
`ai_tutor.<section>` (for example `ai_tutor.chat_model`). The registry falls back to entry points
when no folder matches. No v1 provider needs this.

`ProviderContext` gives a provider the resolved paths, a logger, the worker threads, and a way to
resolve its own sub-providers (the composed knowledge base asks it for its `vector_index`).

`ai_tutor.composition.build(profile, paths)` loads each named provider from the registry, passes
it its section, and returns the wired services. The API calls it at startup.
`backend/tools/corpus-builder` and `backend/tools/evals` call the same function with a profile. The
API, the corpus build and the evaluations therefore always run the same wiring.

### 7. Engines that run as separate processes

Ollama runs as its own process; llama.cpp's `llama-server` would too. Each provider that needs a
process exports `runtime_services(settings)`, which returns service descriptions:

```json
{ "name": "llm-runtime",
  "exe": "runtime/ollama/ollama.exe", "args": ["serve"],
  "env": { "OLLAMA_HOST": "127.0.0.1:11435", "OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_NUM_PARALLEL": "1" },
  "health": "http://127.0.0.1:11435/api/version", "ready_timeout_s": 60 }
```

`backend/tools/payload` calls it for the shipped profile and writes the result into the signed
`runtime\payload.json`. The launcher starts every service listed there, in order, inside its Job
Object (12 §5). **The launcher has no Ollama-specific code**, so changing engines changes the
payload, not the launcher. An engine that runs inside the backend process (for example ONNX
Runtime GenAI) declares no service.

### 8. Index manifests: swapping safely with data

An index is only valid for the embedder and parser that built it. Every `VectorIndex` stores a
manifest (in `meta`, 06 §2): `embedder_id`, `dims`, `parser_id`, `parser_options`,
`index_provider`, `schema_version`, `corpus_version`, `profile`. At startup the composition root
compares each manifest with the active profile:

| Mismatch | Curated library | Student library |
|---|---|---|
| Embedder or dimensions | Unavailable until a matching content package is installed (`EMBEDDING_MODEL_MISMATCH`) | A re-embed job rebuilds the vectors from the stored chunk text |
| Parser or its options | Allowed; logged. Rebuilt at the next content release. | Allowed; logged. Re-parse from the stored PDF if kept (D-5). |
| Index provider | Refused: install the content package built for the new index | Migrated with `backend/tools/index-migrate` (§9) |

### 9. Swap playbooks

| Swap | Write | Change | Re-run | Release |
|---|---|---|---|---|
| Another model, same engine (qwen2.5 → qwen3.5) | Nothing (perhaps a template set in `tutor/templates/`) | `chat_model.model`, model pins | Latency, memory, groundedness evals | Runtime layer (weights) |
| Another LLM engine as a separate process (Ollama → `llama-server`) | A folder in `llm/providers/`: `ChatModel` and `runtime_services()` | Profile, engine pins | Conformance kit, then all evals | Runtime (binary, weights) + app (provider) |
| An in-process LLM engine (ONNX Runtime GenAI, OpenVINO) | A folder in `llm/providers/`: `ChatModel` | Profile, pins | Same, plus the memory gate | Same |
| Another embedding model | Nothing if the same engine serves it, else a folder in `llm/providers/` | `embedding_model.*` | Retrieval and groundedness evals | Content (rebuilt index) + runtime; student re-embed runs on the laptop |
| Another vector index (sqlite-vec → LanceDB) | A folder in `rag/providers/`: `VectorIndex` | `knowledge_base.vector_index` | Kit, retrieval eval | Content + app; student index migrated |
| Hybrid search or a reranker | A folder in `rag/providers/`: `LexicalIndex` or `Reranker` | `strategy`, the new section | Retrieval, groundedness, latency evals | App (+ content if the index changes) |
| A different RAG approach altogether | A folder in `rag/providers/`: `KnowledgeBase` (+ one in `ingestion/providers/` if it parses too) | `knowledge_base.provider` | `KnowledgeBase` kit, all evals | App + content |
| Another PDF parser | A folder in `ingestion/providers/`: `DocumentParser` | `document_parser.provider` | Parser kit, ingestion comparison, retrieval eval | App + content |
| Another STT or TTS engine | A folder in `speech/providers/` | `speech_to_text` or `text_to_speech` | Kit, STT gate (04 §5.3) or listening check | Runtime (models) + app |

Nothing outside the swapped component's `providers/` folder changes in any row, apart from the
profile, the pins and, for an engine that needs a new library, one extra in
`backend/pyproject.toml`. `tutor`, `api`, `frontend` and `launcher` never change.

#### Example: replace Ollama with llama.cpp's `llama-server`

1. Create `ai_tutor/llm/providers/openai_compat/`: implement `ChatModel` (and `EmbeddingModel` if
   used) against the OpenAI-compatible HTTP API that `llama-server` exposes. Map its errors to
   tutor errors and its timing fields into `UsageReport`. Export `runtime_services()` for
   `llama-server.exe`.
2. Make it pass `ChatModelContract` (and `EmbeddingModelContract`) in CI.
3. Add `backend/profiles/reference-8gb-llamacpp.toml`, identical except `[chat_model] provider =
   "openai-compat"` and its settings.
4. Pin `llama-server` and the GGUF weights in `packaging/pins/`.
5. Run latency, memory and groundedness evaluations for both profiles on the reference laptop and
   compare (10 §5).
6. Ship by changing the profile in the payload. Roll back the same way.

The same provider also covers any other engine with an OpenAI-compatible server, which is why it
is the planned second `ChatModel` provider (§10).

#### Example: move student libraries to a new vector index

`backend/tools/index-migrate --from <profile A> --to <profile B>` reads every book through the old
provider's `iter_chunks()` and writes it through the new provider's `upsert()`, re-using the stored
vectors when the embedder is unchanged. It needs only the two providers' ports, so it works for any
pair. The launcher runs it once after an update that changes `index_provider`.

### 10. Conformance kits

Each component's `testing` package holds one abstract pytest class per port it owns
(`ai_tutor.llm.testing.ChatModelContract`, `ai_tutor.rag.testing.VectorIndexContract`, …). A
provider's tests subclass it and supply a fixture:

```python
# ai_tutor/llm/providers/ollama/tests/test_contract.py
from ai_tutor.llm.testing import ChatModelContract

class TestOllamaChatModel(ChatModelContract):
    @pytest.fixture
    def model(self, ollama_server):          # starts a real or recorded server
        return create_chat_model({"host": ollama_server.url, "model": "qwen2.5:1.5b"}, test_context())
```

| Kit | Checks (examples) |
|---|---|
| `ChatModelContract` | Deltas then exactly one `Completed`; deltas join to the full text; `aclose()` stops generation within 1 s; `max_tokens` honoured; engine down raises `ModelUnavailable`; `UsageReport` filled as the capabilities claim |
| `EmbeddingModelContract` | Fixed `dims`; batch order kept; the same text gives the same vector; query and document roles accepted |
| `VectorIndexContract` | Grade and subject filters applied inside the search (still *k* results when other grades are closer); a book is invisible until `activate`; `delete` removes vectors; `iter_chunks` round-trips; manifest round-trips |
| `KnowledgeBaseContract` | Retrieval respects filters and the distance cut-off; added books become searchable only when complete; removal is complete |
| `DocumentParserContract` | Fixture PDFs yield chunks with page numbers; a scanned PDF raises `UnreadableDocument("no_text_layer")`; a bad chapter is skipped and reported, not fatal |
| `SpeechToTextContract`, `TextToSpeechContract` | Final transcript on silence and on stop; empty audio gives empty text; WAV format and sample rate as declared |

**Every port gets a second implementation early,** so its shape is proven before the team depends
on it. The fakes in the same `testing` packages (`FakeChatModel` and `FakeEmbeddingModel` in `llm`,
`InMemoryVectorIndex` in `rag`, `FakeSpeech` in `speech`) pass the kits and also drive the CI tests.
For `ChatModel`, `llm/providers/openai_compat` is built in M1 far enough to pass the kit against
`llama-server`, though it is not shipped.

### 11. What this costs

- **More folders than the POC.** Six components with the same shape, each with ports, providers,
  kits and tests. One backend distribution, one lockfile and one `uv sync` keep the plumbing small,
  and the Taskfile hides the rest (07 §5).
- **Lowest-common-denominator risk.** A port that hides useful engine features makes swaps easy
  and the product worse. Capabilities and per-provider settings are the answer; growing the port is
  allowed when two providers need the same thing.
- **Extras must match the profile.** A provider's engine library is an optional extra of the
  backend. Developers install all of them (`uv sync --all-extras`). The payload build installs the
  ones the shipped profile names, and startup fails with the profile key path if a named provider's
  library is missing.
- **Discipline.** The import rules (07 §4) and the conformance kits are what keep the design honest.
  Both run in CI on every pull request.

## 15 · Logging and measurement

> **Status:** Draft v0.1 · **Owner:** Backend lead, with the QA lead for §6 · **Last reviewed:** not yet

Logging has two jobs here, and this document designs both:

- **Investigation.** A developer finds out what happened in one turn, on their own machine or
  from a pilot laptop's log bundle: where the time went, what failed, and in what order.
- **Evaluation.** The numbers that every latency claim and release gate (10 §6) is measured from:
  `ttft_ms`, `first_audio_ms` and the rest, recorded the same way on every run so two runs can be
  compared.

It builds on what the POC already measures (`apps/backend/app/services/turnlog.py`,
`packaging/windows/benchmark.py`) and replaces the summary in 02 §10. Where the code lives is
added to 07 in a later change.

### 1. Rules

1. **One turn, one record.** Every turn that starts produces exactly one record, whether it
   completes, is cancelled or fails. The CSV row and the log line are written from that record, so
   they never disagree.
2. **One name, one meaning.** A field has the same name and definition in the log, the CSV, the
   API and the evaluation report. The unit is in the name: `_ms`, `_s`, `_mb`, `_chars`,
   `_tokens`.
3. **Local files only.** Nothing is sent anywhere (01 §3). The UI reports to the backend over
   loopback, and the backend writes to the log directory.
4. **No student text.** Logs and CSVs carry ids, counts, lengths, durations and codes, never what
   a student asked or was told (§8).
5. **Logging never slows or stops a lesson.** Files are written off the event loop, and a failed
   write is a warning, not an error the student sees (§9).
6. **Measure both halves.** The backend measures where the time goes. The UI measures what the
   student feels. They join on `turn_id`.

### 2. Outputs

| Output | Written by | Format | For | On in |
|---|---|---|---|---|
| `logs\backend.log` | tutor-api | JSON lines, rotating 10 MB × 5 | Investigation: every event, with its ids | dev, packaged |
| Console | tutor-api | One readable line per event | A developer watching a run | dev |
| `logs\turns-backend.csv` | tutor-api, from the turn record | CSV, one row per turn (§4) | Evaluation: where the time went | dev, packaged |
| `logs\turns-frontend.csv` | tutor-api, from the UI's report | CSV, one row per turn (§5) | Evaluation: what the student felt | dev, packaged |
| `logs\prompts.jsonl` | tutor-api | JSON lines: the exact messages, options and answer of each turn | Prompt and retrieval debugging | **dev only** (§8) |

`launcher.log`, `ollama.log` and `backend.stdio.log` are unchanged (08 §6, 12 §8).

```mermaid
flowchart LR
  subgraph laptop["One laptop"]
    UI["Tutor UI<br/>turn clock"] -- "turn request, X-Request-ID" --> MW["tutor-api<br/>request middleware"]
    UI -- "POST /telemetry/turns" --> TEL["telemetry route"]
    MW --> TS["TurnService<br/>marks → turn record"]
    TS --> TL["TurnLog<br/>writer thread"]
    TL --> CB["turns-backend.csv"]
    TL --> BL["backend.log"]
    TEL --> CF["turns-frontend.csv"]
    MW --> BL
    TS -. "dev only" .-> PL["prompts.jsonl"]
  end
  CB --> EV["evals tool<br/>joins on turn_id"]
  CF --> EV
  RR["run results<br/>question ids → turn_ids"] --> EV
  EV --> REP["report: n, p50, p90"]
  BL --> DEV["developer: console, jq"]
```

### 3. The event log

#### 3.1 Line shape

Every line is one JSON object (wrapped here to fit):

```json
{"ts":"2026-10-08T09:41:12.503Z","level":"INFO","logger":"ai_tutor.api.telemetry.turns",
 "event":"turn.completed","msg":"turn completed: ttft 4120 ms, total 12950 ms",
 "request_id":"7f3c0d9e21ab","session_id":"5be1…","turn_id":"9a1e…",
 "ttft_ms":4120,"total_ms":12950,"retrieval_ms":64,"prefill_ms":3870,"load_ms":3,"…":"…"}
```

| Field | When | Meaning |
|---|---|---|
| `ts` | Always | UTC, ISO 8601, milliseconds |
| `level` | Always | `DEBUG`, `INFO`, `WARNING` or `ERROR` (§3.4) |
| `logger` | Always | The module's logger name, such as `ai_tutor.tutor.turns` |
| `msg` | Always | A sentence for a person |
| `event` | Event lines | A stable dotted name from §3.3, for tools and `jq` |
| `request_id`, `session_id`, `turn_id`, `job_id` | When known | Taken from the context (§3.2), never passed by hand |
| `exc` | Errors | Exception type, message and stack |
| Event fields | Event lines | snake_case, with the unit in the name, as listed in §3.3 |

Plain lines such as `logger.warning("Ollama is not reachable at %s: %s", host, error)` stay as
they are and get the context ids automatically. An **event** is for a line that a tool or a
person will filter on. It is written with a small helper so its fields stay structured:

```python
logger = logging.getLogger(__name__)
log_event(logger, "model.warmed", chat_model=model.id, warm_ms=812)
```

The dev console shows the same line in a readable form: the sentence, or the event and its
fields when it has no sentence of its own.

```text
09:41:12.503 INFO    api.telemetry.turns  turn completed: ttft 4120 ms, total 12950 ms, prompt 402 tokens, answer 650 chars  turn=9a1e4c2b
09:41:08.447 INFO    tutor.turns  turn.stage stage=streaming at_ms=4120 first_token_wait_ms=3980  turn=9a1e4c2b
```

#### 3.2 Context ids

| Id | Set by | Lives for |
|---|---|---|
| `request_id` | Request middleware: the `X-Request-ID` header if it is 8–64 letters, digits or `-`, else a new one. Echoed in the response and in problem+json for a 500 (02 §9). | One HTTP request or stream |
| `session_id` | The routes, from the path | The request |
| `turn_id` | TurnService, when `start()` accepts a turn | The turn's request and stream |
| `job_id` | IngestionService | One ingestion job |

The ids live in `contextvars`, and a logging filter copies them onto every record. Three rules
keep them attached:

- The middleware is pure ASGI, not Starlette's `BaseHTTPMiddleware`. It has to see the end of an
  SSE stream to time it and to notice a client that went away, and it must not wrap the stream.
- Work sent to a thread pool (speech, SQLite) runs inside `contextvars.copy_context().run`, as
  `asyncio.to_thread` does. `loop.run_in_executor` alone does not copy the context.
- The ingest worker process (ADR-0007) sends its records to the API process over its job pipe,
  and they are written to `backend.log` with the job's `job_id`.

A test checks that every line of a turn, from the request to `turn.completed`, carries its
`request_id` and `turn_id`.

#### 3.3 Event catalogue

| Event | Level | When | Fields |
|---|---|---|---|
| `app.started` | INFO | Logging is configured | `app_version`, `profile`, `profile_hash`, `packaged`, `run_label`, `python`, `os`, `cpu`, `logical_cpus`, `ram_total_mb`, `ram_free_mb`, `log_dir` |
| `model.warmed` | INFO | Warm-up finished | `chat_model`, `warm_ms` (wall time: Ollama reports `load_duration` 0 on a load-only call, POC), `model_digest` when the provider knows it |
| `model.warm_failed` | WARNING | Warm-up failed | `chat_model`, `code` |
| `library.opened` | INFO; WARNING when it has no books | The student library is open, before the first question | `db_path`, `books`, `chunks`, `chunks_by_grade_subject` (such as `{"9/science": 58}`) |
| `app.stopping` | INFO | The launcher asked for a graceful stop (`POST /internal/shutdown`, 12 §4) | `reason` |
| `app.ready` | INFO | Every component reports ready | `startup_ms`, from the start of the lifespan |
| `http.request` | INFO; DEBUG for `/ready`, `/health` and telemetry posts | A request or stream ends | `method`, `route` (the template, not the path), `status`, `duration_ms`, `client_gone` |
| `turn.refused` | INFO | `start()` refuses a question | `code`: `TURN_IN_PROGRESS`, `MODEL_UNAVAILABLE`, `SESSION_NOT_FOUND` |
| `turn.stage` | INFO | A turn reaches a mark (§4.1): `accepted`, `retrieved`, `streaming`, `done`, or `abandoned` when the client left before the stream began | `stage`, `at_ms` since the turn started, plus the stage's own durations: `health_ms` (accepted); `stream_wait_ms`, `retrieve_call_ms`, `retrieval_ms`, `passages_found` (retrieved); `first_token_wait_ms` (streaming); `streaming_ms`, `load_ms`, `prefill_ms`, `generation_ms`, tokens, `tokens_per_s`, `max_gap_ms` (done) |
| `turn.prompt` | INFO | The prompt is built and sent to the model | `build_ms`, `messages`, `prompt_chars` |
| `rag.retrieved` | INFO | A retrieval ends, from a turn (`LocalKnowledgeBase`) or from `POST /rag/retrieve` | `retrieval_ms`, `passages`; turns also log `thread_wait_ms`, the wait for a worker thread |
| `rag.searched` | INFO | The SQLite/E5 index answers a query | `grade`, `subject`, `k`, `max_distance`, `distances` (the `k` nearest, closest first, including those over `max_distance`), `chunks` (how many passed), `embed_ms`, `lock_wait_ms` (the index lock, shared with ingestion), `search_ms` |
| `embedding.loaded` | INFO | The E5 model is loaded into memory | `load_ms` |
| `embedding.encoded` | INFO for queries, DEBUG for passages | Texts are embedded | `kind`, `texts`, `chars`, `lock_wait_ms`, `load_ms` (non-zero only on the call that loaded the model), `encode_ms` |
| `embedding.warmed` | INFO | The startup warm-up loaded E5 and embedded one text, so the first question does not pay the load | `warm_ms` |
| `embedding.warm_failed` | WARNING | The embedding warm-up failed; the first retrieval loads the model instead | `code` |
| `turn.completed` | INFO, or WARNING when slow | A turn ends, whatever its status | Every `turns-backend.csv` column, plus `slow`: the thresholds it crossed (§3.5) |
| `client.timings` | DEBUG | The UI posts its timings | The `turns-frontend.csv` row |
| `ui.error` | WARNING | The UI reports an error (§5.3) | `event`, `message`, `turn_id` |
| `stt.final` | INFO | A transcript is final | `audio_ms`, `decode_ms`, `stt_final_ms`, `reason` |
| `tts.clip` | DEBUG | A clip is synthesized | `chars`, `synth_ms`, `audio_ms` |
| `ingest.stage` | INFO | An ingestion stage ends | `stage`, `stage_ms`, `pages`, `chunks` |
| `ingest.finished` | INFO, or WARNING when failed | A job ends | `status`, `total_ms`, `pages`, `chunks`, `code` |
| `retention.purged` | INFO | The history purge runs (06 §7) | `sessions`, `turns` |

Speech and ingestion events are specified now so their names are settled. They are implemented
with those components.

#### 3.4 Levels

| Level | Meaning | Examples |
|---|---|---|
| `ERROR` | A bug or a broken install. Someone should look at it. | An unexpected exception (with its stack), a migration that failed |
| `WARNING` | Handled, but the student noticed or the tutor was degraded | Model unreachable, a turn failed or was slow, a log write failed |
| `INFO` | One line per thing that happened, at the level of a request, a turn, a stage of a turn or a job | `turn.completed`, `turn.stage`, `rag.searched`, `http.request`, `model.warmed` |
| `DEBUG` | Detail for one investigation | Passage embeddings during ingestion, polls, the UI's posted timings |

**Never one line per token**, at any level: an answer is about 400 of them.

#### 3.5 Configuration

A `[logging]` section in the profile (14 §5), overridable like any other key, for example
`AITUTOR__LOGGING__LEVEL=DEBUG`:

```toml
[logging]
level           = "INFO"                        # for every ai_tutor.* logger
levels          = "ai_tutor.tutor=DEBUG"        # per logger, comma-separated, optional
console         = "pretty"                      # pretty | json | off
file            = true                          # backend.log in the log directory
turn_csv        = true                          # turns-backend.csv and turns-frontend.csv
capture_prompts = true                          # prompts.jsonl; refused when PACKAGED
slow_ttft_ms    = 6500                          # the p90 targets in 01 §5.1: a turn over
slow_total_ms   = 20000                         # either is logged at WARNING
```

| Setting | dev | test | reference-8gb (packaged) |
|---|---|---|---|
| `level` | INFO | WARNING | INFO |
| `console` | pretty | off: pytest captures logs | off: the launcher already captures standard output in `backend.stdio.log` |
| `file`, `turn_csv` | on, in `backend/logs/` | off: tests use an in-memory `TurnLog` | on, in `AITUTOR_LOG_DIR` |

A profile without a `[logging]` section logs to the console only, at INFO.
| `capture_prompts` | on | off | refused |

The log directory is `AITUTOR_LOG_DIR` (02 §8), or `backend/logs/` in development, which git
ignores. `AITUTOR_RUN_LABEL` names a run (for example `exp007-k3`). It goes into `app.started` and
every turn row, so a developer's A/B runs on one machine stay apart.

#### 3.6 Writing

- Handlers sit behind a `QueueHandler`. The event loop only enqueues a record, and one
  `QueueListener` thread formats it and writes it to the console and the file.
- `uvicorn` and `uvicorn.error` go through the same handlers. Uvicorn's access log is turned off:
  `http.request` replaces it, with the request id and the route template.
- Logging is configured when the app starts (its lifespan) and put back when it stops, so
  `uvicorn --factory` in development, the packaged entry point and the tests behave the same.
  Uvicorn's first two lines come before that and keep its own format.

### 4. The turn record

#### 4.1 Clock and marks

TurnService takes `time.perf_counter()` marks as a turn runs. Every backend duration is the
difference between two of them, or a time the engine reports.

```text
 start() called     accepted        retrieved                        first token          last token
      │── accept_ms ──│── retrieval_ms ──│── prompt, then engine: load_ms + prefill_ms ──│── generation_ms ──│
      │──────────────────────────────── ttft_ms ─────────────────────────────────────────│
      │──────────────────────────────────────────── total_ms ───────────────────────────────────────────────│
```

The clock starts when `start()` is called, the first line of the route, which is "backend
receives question" in 01 §5.1. `accept_ms` covers the session lookup and the model health check.
`retrieval_ms` is measured inside the `KnowledgeBase` provider. `load_ms`, `prefill_ms` and
`generation_ms` come from the provider's `UsageReport`, so they keep their meaning when the
engine changes (14 §3).

#### 4.2 `turns-backend.csv`

The POC's columns come first, in the POC's order. Columns are added only at the end and never
repurposed (02 §10).

| # | Column | Meaning | Since |
|---|---|---|---|
| 1 | `ts_utc` | When the row was written (the turn's end), UTC, to the second | POC |
| 2 | `turn_id` | | POC |
| 3 | `session_id` | | POC |
| 4 | `question_chars` | Length of the question. Never its text. | POC |
| 5 | `history_msgs` | Earlier questions carried into the prompt. Always 0 since v1 sends every question on its own (02 §5); the POC carried 1 for a follow-up and counted messages before 17 Sep. | POC |
| 6 | `retrieval_ms` | Embed, search and merge, measured by the `KnowledgeBase` provider. The POC also counted fitting the excerpts, which takes under a millisecond. | POC |
| 7 | `sources` | Passages retrieved, including any the budget cut | POC |
| 8 | `context_chars` | Excerpt characters in the prompt, after the budget | POC |
| 9 | `prompt_tokens` | The whole prompt as the engine counts it (Ollama's `prompt_eval_count`), cached tokens included | POC |
| 10 | `prefill_ms` | Engine-reported time reading the prompt | POC |
| 11 | `ttft_ms` | `start()` called → first answer token (§4.1) | POC |
| 12 | `completion_tokens` | | POC |
| 13 | `generation_ms` | Engine-reported time writing the answer | POC |
| 14 | `tokens_per_second` | `completion_tokens` ÷ `generation_ms` | POC |
| 15 | `load_ms` | Engine-reported model load; near zero when the model was already in memory | POC |
| 16 | `total_ms` | `start()` called → last token | POC |
| 17 | `answer_chars` | Length of the answer | POC |
| 18 | `profile` | Profile name | v1 (02 §10) |
| 19 | `chat_model` | `ChatModel.id`, such as `ollama:qwen2.5:1.5b` | v1 (02 §10) |
| 20 | `status` | `completed`, `cancelled` or `failed` | New |
| 21 | `finish_reason` | `stop` or `length`; empty unless completed | New |
| 22 | `error_code` | The `TutorError` code of a failed turn, `INTERNAL` for a bug | New |
| 23 | `last_stage` | How far the turn got: `accepted`, `retrieved`, `streaming` or `done` | New |
| 24 | `accept_ms` | `start()` called → accepted | New |
| 25 | `passages_read` | Passages given to the model, after the budget (the POC benchmark's name) | New |
| 26 | `prompt_chars` | Characters in all the messages sent | New |
| 27 | `max_gap_ms` | Longest pause between two answer deltas: a stall | New |
| 28 | `idle_s` | Seconds since the previous turn ended; empty for the first turn after start | New |
| 29 | `power` | `ac` or `battery` as the turn starts running; empty where unknown (read on Windows only) | New |
| 30 | `free_ram_mb` | Available physical memory as the turn starts running (read on Windows and Linux) | New |
| 31 | `template_set` | The prompt template set | New |
| 32 | `profile_hash` | First 12 hex digits of the SHA-256 of the profile after overrides and before paths are filled in, so the same settings hash the same on every laptop | New |
| 33 | `app_version` | The backend's version; in development, and in a packaged test build, with the git commit, such as `0.1.0+27fe940` | New |
| 34 | `run_label` | `AITUTOR_RUN_LABEL`, or empty | New |

Columns 28–30 are there because the slow turns on school laptops are mostly explained by the
machine, not the code: back-to-back questions throttle the CPU by 21–27 % (exp006), and battery
power and memory pressure slow it further.

#### 4.3 Cancelled and failed turns

The record is written in the turn's `finally`, so a turn the student stopped and a turn that
failed both get a row. Their durations are filled up to `last_stage` and left empty after it. A
question refused by `start()` never became a turn: it is a `turn.refused` event, not a row.

#### 4.4 File rules (carried over from the POC)

- The header is written when the file is created. A file whose header differs from the current
  columns is set aside as `turns-backend-old-<stamp>.csv` and a new one started. Appending under an
  older header shifts every value along and still looks plausible: the POC benchmark hit this once.
- At the first write of a new month the file is set aside as `turns-backend-<yyyy-mm>.csv`, so the
  launcher can delete files older than 90 days (06 §7).
- UTF-8 with a byte-order mark (`utf-8-sig`), so Excel reads it correctly. Python writes the mark
  only when the file is new.
- Empty cell for an unknown value; `1`/`0` for booleans.
- `TurnLog.record()` only enqueues. A failed write logs one warning and the turn carries on.

### 5. UI measurements

#### 5.1 `turns-frontend.csv`

The UI keeps a turn clock on `performance.now()`. Every duration counts from **sent**: just
before the turn request goes out, after any session creation, so the first question of a
conversation is not charged for making the session.

| # | Column | Meaning | Since |
|---|---|---|---|
| 1 | `ts_utc` | Written by the backend when the row arrives | POC |
| 2 | `turn_id` | From `turn.started` | POC |
| 3 | `session_id` | | POC |
| 4 | `ttft_ms` | Sent → first token **painted** (the next animation frame after it is rendered). Not the backend's `ttft_ms`: the report always says which one it means (§6). | POC |
| 5 | `first_sentence_ms` | Sent → first sentence handed to the voice | POC |
| 6 | `first_audio_ms` | Sent → the first clip's `playing` event | POC |
| 7 | `full_reply_ms` | Sent → last token painted | POC |
| 8 | `fully_spoken_ms` | Sent → the last clip's `ended` event | POC |
| 9 | `answer_chars` | | POC |
| 10 | `input_mode` | `voice` or `text` | v1 (`openapi.yaml`) |
| 11 | `stt_final_ms` | Last voiced audio frame → final transcript. Measured by the speech component and sent in the WebSocket `final` message; the UI passes it on. | v1 (`openapi.yaml`) |
| 12 | `status` | `completed`, `cancelled` (the student pressed Stop or asked again) or `failed` | New |

The file follows the rules in §4.4.

#### 5.2 Sending

The UI posts `ClientTurnTimings` once per turn, when it ends for any reason, with
`keepalive: true` so a page being closed still sends it. It never waits for the answer and never
shows an error for it. The route keeps only the known fields and clamps ids to what the backend
issues (POC, `routers/telemetry.py`).

#### 5.3 UI logs

- `lib/logger.ts` writes to the browser console in development, including the POC's `[timing]`
  lines.
- On a pilot laptop nobody can open DevTools, so UI warnings and errors are posted to the backend
  (`POST /api/v1/telemetry/events`, proposed for M1) and logged as `ui.error`. A message is cut to
  300 characters and the endpoint takes at most 20 per minute. The UI never puts a question or an
  answer in one.

#### 5.4 Developer overlay

`?debug=1` on the tutor screen shows the last turn's numbers next to the answer: the backend
timings from `answer.completed` and the UI's own marks. A developer sees where the time went
without opening a file. It shows numbers only, so it is safe in any build.

### 6. Evaluation numbers

#### 6.1 Where each number comes from

| Number | File and column | Clock | Target |
|---|---|---|---|
| `stt_final_ms` | `turns-frontend.csv` `stt_final_ms` | Backend speech | 01 §5.1 |
| `ttft_ms` | `turns-backend.csv` `ttft_ms` | Backend | 01 §5.1 |
| `first_audio_ms` | `turns-frontend.csv` `first_audio_ms` | UI | 01 §5.1 |
| `full_reply_ms` | `turns-frontend.csv` `full_reply_ms` | UI | 01 §5.1 |
| Spoken wait | `stt_final_ms` + `first_audio_ms`: student stops speaking → first sound | Both | 04 §8 |
| Overhead | backend `ttft_ms` − `accept_ms` − `retrieval_ms` − `load_ms` − `prefill_ms`: time no stage explains | Backend | – |
| Delivery | UI `ttft_ms` − backend `ttft_ms`: transport and rendering | Both | – |

The report computes the last three. They are not CSV columns.

#### 6.2 Identifying a run

- The evals tool (10 §5) keeps its own results file: run id, label, question id and the `turn_id`
  each question got. It joins that to both CSVs on `turn_id`, as the POC benchmark does.
- Each row carries `profile`, `profile_hash`, `chat_model`, `template_set`, `app_version` and
  `run_label`, so a row can be traced to the settings that produced it without the run's notes.
- The report starts with the machine facts from `app.started` and the `model_digest` from
  `model.warmed`.

#### 6.3 Report rules

1. Every number is reported as n, p50, p90 and mean. Percentiles use the nearest rank. With fewer
   than 10 turns, p90 is shown as "–".
2. **Grounded turns only** (`passages_read` > 0). An ungrounded turn prefills about 130 tokens
   instead of about 650 and finishes in a fifth of the time (POC benchmark). Ungrounded turns are
   counted, not averaged in.
3. **Warm turns only.** A turn with `load_ms` over 500 is cold and is reported on its own line (the
   500 is an estimate; check it in M0).
4. **Topic questions and follow-ups separately**, as the question set labels them, because prefix
   reuse differs by model (D-1).
5. **Completed turns only.** Cancelled and failed turns are reported as rates.
6. **Paced like a student** (10 §4). The report shows the median `idle_s` and any turn on battery,
   so a throttled run is visible.
7. **Like for like.** Two runs are compared only on the same machine, question set and pacing. The
   report prints `profile_hash`, `chat_model` and `app_version` for both and flags every difference
   except the one under test.

### 7. Investigation playbook

| Symptom | Look at | What it tells you |
|---|---|---|
| One answer was slow | Its `turn.completed` line or CSV row | The largest of `accept_ms`, `retrieval_ms`, `load_ms`, `prefill_ms`, `generation_ms` is where the time went. A large overhead (§6.1) points at our code or the HTTP hop to the engine. |
| The first answer after start was slow | `load_ms`, and `model.warmed` | The question beat the warm-up, or the warm-up failed. |
| Answers became slow mid-session | `load_ms` over 500 on a later turn | The model was unloaded and loaded again: `keep_alive` expired, or a request used other options. Ollama keys a loaded model by its options, `num_ctx` included. |
| Follow-ups are slower than topic questions | `prefill_ms` per `prompt_tokens` | Near a cold read's (about 10 ms a token on the reference laptop) means the prefix was not reused (D-1, 05 §2). `prompt_tokens` counts cached tokens too, so it cannot show reuse on its own. |
| Slow on some laptops or at some times | `power`, `free_ram_mb`, `idle_s` | Battery, memory pressure, or throttling after questions in quick succession. |
| The answer paused mid-way | `max_gap_ms`, then `ollama.log` at that time | The engine stalled; the UI did not. |
| The screen felt slower than the numbers | Delivery (§6.1); `first_audio_ms` − `first_sentence_ms` | Transport or rendering; or the voice was slow to synthesize. |
| The answer was cut off | `finish_reason` = `length` | `generation.max_tokens` was reached. |
| Answers never use the textbook | `library.opened`, then `distances` in `rag.searched` | No books, or none for that grade and subject: check `db_path`. An empty `distances` list means the index has nothing to compare against. Distances that are all over `max_distance` mean the threshold rejected them. |
| "The answer stopped" banner | `status` = `failed`, `error_code`, `last_stage`; `ollama.log` | Engine error, timeout, or a crash mid-stream, and at which stage. |
| A 500 | The `ERROR` line with the request id from the problem+json | The stack trace. |
| An odd answer (development) | `prompts.jsonl` for the `turn_id` | The exact messages and excerpts the model read. |

Useful `jq` recipes:

```sh
jq -c 'select(.turn_id == "9a1e…")' logs/backend.log                         # one turn's whole story
jq -c 'select(.event == "turn.completed" and .slow)
       | {ts, turn_id, ttft_ms, load_ms, prefill_ms, power, idle_s}' logs/backend.log  # slow turns
jq -c 'select(.level == "WARNING" or .level == "ERROR")' logs/backend.log      # everything that went wrong
```

### 8. Privacy rules

- **Never** in a log or CSV: question, answer, transcript, passage or prompt text, audio, a display
  name, or the name or title of a book or file a student added.
- **Allowed:** random ids, counts, lengths, durations, error codes, model and profile names, and
  curated book ids.
- `prompts.jsonl` is for development. When `PACKAGED` is set, startup refuses `capture_prompts`
  even if a profile asks for it, and logs a warning.
- Our code never puts student text in a log argument or an exception message. A line received
  from an engine is logged by its length only, because it may hold answer text.
- **A sentinel test enforces this.** CI runs a turn with packaged settings, a marker string in the
  question and another in the fake model's reply, then reads every file in the log directory:
  neither marker may appear.
- Because of these rules `logs\` can go into the support bundle (08 §6); `state\` still cannot
  (09 §4).

### 9. Cost rules

- The event loop only enqueues. The file, the console and the CSVs are written by background
  threads.
- No line per token. Polls, SSE pings and system events log at `DEBUG`.
- A failed log or CSV write never fails a request. The POC's rule: "a latency log must never be the
  reason a lesson stops."
- Logging costs under 1 ms of event-loop time per turn (estimate; measure it once in M0 with
  logging on and off).

### 10. What changes in the current code

| # | Before | Change | Status |
|---|---|---|---|
| 1 | No logging set-up: uvicorn's defaults, plain text, console only | Configure from `[logging]` when the app starts: JSON file, readable console, queue (§3.5–§3.6) | Done |
| 2 | No request id | Pure-ASGI middleware: `X-Request-ID`, context ids, `http.request` (§3.2); `request_id` in problem+json | Done |
| 3 | `ttft_ms` and `total_ms` started in `TurnService.run()`, after `start()`'s model health check, so they read low by that round trip | Start the clock when `start()` is called; record `accept_ms` | Done |
| 4 | Only completed turns were logged, as one free-text line | A turn record for every turn that started, written in `finally` (§4.3); `turn.refused` and `turn.stage` | Done |
| 5 | `UsageReport` carried `generation_ms` and `load_ms`, but nothing recorded them | CSV columns 13–15 | Done |
| 6 | The Ollama provider logged up to 200 characters of a malformed stream line, which may be answer text | Log its length only (§8) | Done |
| 7 | Warm-up logged success without its duration | `model.warmed` with `warm_ms`, `model.warm_failed` with the code | Done |
| 8 | The UI records no timings, and `/api/v1/telemetry/turns` is not implemented | Turn clock in the UI (§5), the telemetry route and `turns-frontend.csv` | To do |
| 9 | `model.warmed` has no `model_digest` | The `ChatModel` port reports the model's revision when the engine knows it | To do |

### 11. Contract and document changes

Made in the same pull requests as the code (README § Working on this pack):

- `openapi.yaml`: `ClientTurnTimings` gains `status`. The STT `final` message gains
  `stt_final_ms`. `POST /api/v1/telemetry/events` is added for UI warnings and errors (M1).
- 02 §8: `AITUTOR_RUN_LABEL` in the settings table (done; the `[logging]` keys are in §3.5).
- 06 §7: the CSVs are set aside monthly, and the launcher deletes them after 90 days.
- 07: where the logging, telemetry and evaluation code lives. **Added later.**
- 10 §5: the report rules in §6.3 apply to every latency and memory suite.

### 12. Alternatives considered

- **OpenTelemetry.** A standard model for spans and metrics, but no collector runs on an offline
  laptop, it adds pinned dependencies to every install, and a turn is one request in one process:
  the marks in §4.1 give the same breakdown. Event and stage names are chosen so they could
  become span names later.
- **structlog or loguru.** A nicer API for one more dependency, and `common` must stay standard
  library only (07 §4). A JSON formatter, a context filter and `log_event()` cover what is needed.
- **A metrics endpoint (Prometheus style).** Nothing would scrape it, and counters and histograms
  lose the per-turn rows the evaluations need: the p90 of 20 questions comes from the rows, not
  from buckets.
- **Measurements in `state.db`.** It holds student text and is excluded from the support bundle,
  and the measurements must be in the bundle. A CSV also opens in a spreadsheet.
- **Only `backend.log`, no CSVs.** Rotation at 50 MB loses history, and the CSVs are the format
  every POC number was measured in.

### 13. Open questions

1. Should cancelled turns count toward latency at all? Proposed: no, reported as a rate (§6.3).
2. Is 500 ms of `load_ms` the right line between cold and warm? Check against what Ollama reports
   for a resident model on the reference laptop.
3. Is the UI error endpoint needed for the pilot, or can it wait for M1?
4. How many days does `backend.log` (5 × 10 MB) hold at INFO in a school day's use? The weekly
   bundle review (11 §1) needs a full week. Measure in M0.
5. `power` and `free_ram_mb` need Windows calls through `ctypes`. Keep them in the backend, or
   have the launcher sample the machine and the backend read it?

## Decision records (ADRs)

### ADR-0001 · Borderless Chrome/Edge window, not Electron

**Status:** Accepted · **Date:** 6 Oct 2026 · **Deciders:** AI Tutor team, after a vote and discussion

#### Context

Two ways to put the tutor on screen were built and measured side by side on 3–5 Oct 2026:

- **Electron**, the AFE app: a packaged desktop app with its own bundled Chromium and Node.
- **Borderless**, this repo: the installed Chrome or Edge opened as an `--app` window (no address
  bar) on the local FastAPI backend.

Measurements, all with the same prompt template and model. Only the first run also matched the
retrieved excerpts; in the other two, borderless sent about a third less excerpt text:

| Run | Metric | Borderless | Electron |
|---|---|---|---|
| 8 GB laptop, same prompt and embedding model (20 questions) | Mean, as reported by the tester | 5.77 s | 5.93 s |
| Reference laptop, 5 Oct (14 questions) | Median time to first token | 4.36 s | 5.11 s |
| 3 Oct (20 questions) | Median time to first token | 4.09 s | 4.61 s |

Borderless started answering slightly sooner in all three runs. On the only run with matched
prompts, the difference was within run-to-run noise. Both apps generate text at the same speed
(about 15 ms per character). The team also observed higher CPU use from Electron.

#### Decision

The UI runs in a Chromium app window: Chrome when installed, otherwise Edge, which every
Windows 10/11 laptop has. The launcher opens it with a dedicated profile
(`--profile-directory="AI Tutor"`) and extensions disabled. All logic stays in the backend; the
UI is a plain web app served by the backend.

#### Consequences

- Leaves more CPU and memory for the offline model, which is what the student waits on.
- No bundled browser in the installer or in updates. App updates stay ~156 KB packed.
- **Switching to Electron later is small.** The UI is a standard web app and talks only to the
  backend's HTTP API, so an Electron shell would load the same URL. Nothing in the backend changes.
- The browser version is not pinned. A Chrome or Edge update could change behaviour. Mitigated by
  a nightly end-to-end run on the reference laptop with current browsers.
- An app window is easier to leave (shortcuts, new windows) than a locked-down Electron kiosk.
- With speech moved to the backend (ADR-0002), the app no longer needs Chrome's on-device speech
  recognizer, so Edge is a complete fallback.

**Revisit if** a school requires something a Chrome or Edge window cannot give: lockdown limited
to the tutor (Chrome's policies apply to the whole browser), or a browser version we must ship and
pin ourselves.

#### Alternatives considered

- **Electron.** Pinned Chromium, full window control, kiosk mode. Rejected: heavier on CPU in the
  team's observation, a slightly later first token, a bundled browser in every install, and a
  second runtime (Node) to maintain.
- **A native shell around WebView2.** No browser download and more control. Not evaluated: it
  needs new native code for a benefit the team does not need yet.

### ADR-0002 · Speech runs in the backend: sherpa-onnx STT, Piper TTS

**Status:** Accepted (team decision) · **Date:** 6 Oct 2026 · Speech input amended by
[ADR-0012](#adr-0012--chromes-on-device-recognizer-first-sherpa-as-the-fallback)

#### Context

The POC's English branch does speech in the browser: Chrome's on-device recognizer for input
(needs Chrome 138+ and a downloaded language pack) and a Piper voice running in the browser through
onnxruntime-web for output. The `aibharat-stt` branch did speech in the backend with sherpa-onnx:
IndicConformer for Hindi and Marathi STT, and a Piper Hindi voice for TTS. That design worked, at
about 0.7 s per synthesized sentence. The team has decided on Sherpa for STT and Piper for TTS, with
an Indian English voice.

#### Decision

- STT and TTS run inside tutor-api through **sherpa-onnx**.
- Voice activity detection: **Silero VAD**, in sherpa-onnx.
- STT: the sherpa-onnx offline recognizer, **Whisper base.en int8** by default. Final choice by the
  gates in 04 §5.3 (D-2).
- TTS: sherpa-onnx's VITS engine with the Piper voice **`navgurukul-ai/Indian_accent_60`**.
- The UI only captures microphone audio (16 kHz PCM16 over a WebSocket) and plays WAV clips.

#### Consequences

- Works the same in Chrome, Edge, or Electron. No dependency on Chrome's speech recognizer or its
  language pack.
- One native runtime and one place for model files, pinned and verified in the runtime layer.
  Native multi-threaded inference instead of WebAssembly in the browser.
- Testable in CI with fakes, and in nightly runs with the real models, without a browser.
- The backend's memory grows by an estimated ~0.35 GiB (01 §5.2). Speech competes with the chat
  model for the same 4 cores, so speech gets fixed thread budgets (02 §6).
- Whisper gives no partial text while the student speaks. The protocol allows a streaming model
  later without an API change.
- Piper voices need espeak-ng (GPL-3.0) for phonemes, and the chosen voice has no stated licence.
  Both are open legal items (D-3).

#### Alternatives considered

- **Keep Chrome's on-device recognizer for English.** Rejected: Chrome-only, tied to the Chrome
  version, needs its language pack provisioned on offline machines, and does not run in Electron.
- **Keep Piper in the browser.** Rejected: WebAssembly is slower than native, the 63.5 MB voice sits
  in the browser cache (the POC needed `ensureFreshVoiceModelCache` to manage it), and it is hard
  to test outside a browser.
- **Windows' built-in voices.** Rejected: no Indian English voice is guaranteed on school laptops.

### ADR-0003 · Ollama is the model runtime; every model is pinned per release

**Status:** Proposed (continues the POC) · **Date:** 6 Oct 2026

#### Context

The chat model and the embedding model must run offline on CPU-only Windows laptops. The POC
vendors Ollama v0.32.15 with only its CPU runners (CUDA, ROCm and Vulkan stripped; Vulkan
deliberately, because of open output bugs on Intel Iris Xe), on port 11435.

#### Decision

- Ollama runs both the chat model and the embedding model.
- Every model is pinned in `packaging/pins/` (per profile; `packaging/pins.json` in the POC) by exact
  tag and digest, and the payload build
  verifies it. A model change is a runtime-layer release, and it re-runs the retrieval and
  groundedness evaluations.
- The backend talks to Ollama only through the `ChatModel` and `EmbeddingModel` ports, implemented
  by the `ollama` provider in `llm/providers/` (ADR-0010).
- Request options (`num_ctx`, `keep_alive`, `think`) are identical in the warm-up and in real
  requests. Ollama keys a loaded model by its options, so a mismatch reloads the model.

#### Consequences

- Proven in the POC. Swapping models is a pins change, not a code change.
- One more process to start and supervise (the launcher does it).
- Less control over llama.cpp internals than running it directly.
- Behaviour depends on the model's architecture: qwen3.5 is partly recurrent, so Ollama cannot
  reuse its cache for a prompt that differs from the last one before its end, which is every
  follow-up in today's layout (2.7× slower to the first word than with qwen2.5; 05 §2), and it
  loads a ~1 GB vision tower even for text-only chat. Both feed decision D-1.
- Because of the ports, running `llama-server` directly or another runtime is one new folder in
  `llm/providers/` and a profile change (14 §9). The planned `openai_compat` provider already covers
  `llama-server`.

#### Alternatives considered

- **llama.cpp's `llama-server` directly.** More control and one less layer. Deferred: more
  packaging work for no measured gain yet.
- **onnxruntime-genai.** Fewer suitable models, and less tested by the team.
- **A cloud model.** Not allowed as the only model: the product must work with no internet.
  *Amended by ADR-0013 (16 Nov 2026):* an online model may answer when there is internet, with
  Ollama still the model that always works.

### ADR-0004 · SQLite + sqlite-vec, flat search partitioned by grade

**Status:** Proposed (continues the POC) · **Date:** 6 Oct 2026

#### Context

The curated corpus for both CBSE phases is about 32,000 chunks (05 §6.2). A library must travel to
laptops as one file. In the POC, a search over 5,091 chunks took about 1.7 ms, a small fraction of
the ~70 ms retrieval step, which is mostly the query embedding.

#### Decision

- Each library is one SQLite file with sqlite-vec's `vec0` table: cosine distance, `grade` as the
  partition key, `subject` as a metadata column.
- Search is exact (flat) KNN. No approximate index.
- Text and metadata live in ordinary tables in the same file (06 §2).

#### Consequences

- Exact results, with no index to build, tune or rebuild.
- The grade partition limits each search to one class's books, so cost stays in single-digit
  milliseconds at the planned corpus size.
- Needs a Python built with SQLite extension loading. The vendored CPython has it; macOS's system
  Python 3.9 does not.
- If content updates get too large, sqlite-vec's int8 vectors cut vector size by 4×. Adopt only if
  the retrieval evaluation shows no loss.
- sqlite-vec sits behind the `VectorIndex` port (ADR-0010). Moving to another index (LanceDB,
  FAISS) is a provider swap, and student libraries migrate through the port's `iter_chunks()`
  (14 §9).

#### Alternatives considered

- **An HNSW index** (hnswlib, FAISS). Not needed at this scale; it adds memory and a build step.
- **A vector database service** (Chroma, Qdrant, LanceDB). Another process and more memory on a
  laptop with almost none to spare.
- **Hybrid search with a BM25 leg** (SQLite FTS5). Measured on 4 Sep: the lexical leg returned 0–1
  hits, and the two legs never agreed on a passage that reached the prompt. It added nothing.

### ADR-0005 · Curated and student books live in separate databases

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

In the POC, every book (shipped or added by a student) goes into one `library.db`. In production,
the curated CBSE library is replaced as a whole by content updates: a file swap keeps updates
atomic and lets them be rolled back. Students will also add their own books on the laptop. With one
file, a content update would delete every student's books.

#### Decision

- **Curated library:** `content\current\library.db`. Built centrally, opened read-only and
  immutable, replaced only by content updates.
- **Student library:** `state\user-library.db`. Written only by on-device ingestion, never touched
  by updates.
- Both have the same schema and must be embedded with the same model. Each file stamps its model in
  its `meta` table, and the backend checks both stamps at startup.
- Retrieval searches both and merges by cosine distance (05 §2). Book ids are strings
  (`cbse-…`, `s-…`) because integer ids from two files would collide.

#### Consequences

- Student books survive app and content updates.
- Content updates stay a simple file swap with rollback.
- Two KNN searches per question instead of one: a few milliseconds.
- If an update changes the embedding model, the curated library arrives re-embedded, and the
  student library needs a re-embed job (05 §4.6). The stored chunk text makes that possible
  without re-parsing the PDFs.
- Duplicate detection checks both files (same SHA-256 means same book).

#### Alternatives considered

- **One file, with a `source` column and a merge step during updates.** Rejected: updates would
  need row-level merging on the laptop, which is slow, error-prone, and cannot be rolled back by
  swapping a file.
- **SQLite `ATTACH` of both files on one connection.** Not rejected: it is an acceptable way to
  implement this decision, as long as the files stay separate.

### ADR-0006 · The UI orchestrates a turn over REST, SSE and one WebSocket

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

A voice turn has three stages: speech to text, the answer, and text to speech. Something has to
connect them. The POC branches already did it in the UI: the transcript went to the chat stream
(SSE), and each finished sentence was sent to a TTS endpoint and played back to back. That approach
worked and is understood by the team.

#### Decision

The UI runs the turn. The backend offers three independent capabilities:

1. `WS /api/v1/speech/stt/stream`: audio in, transcript out.
2. `POST /api/v1/sessions/{id}/turns`: question in, answer streamed out as SSE.
3. `POST /api/v1/speech/tts`: one sentence in, one WAV out.

The UI's turn state machine (04 §4) calls them in order, splits the streaming answer into
sentences, prefetches the next clip, and plays the clips back to back.

#### Consequences

- Each API is simple and can be tested on its own. Typed questions use exactly the same path
  without the first step.
- Most of the POC's working UI code carries over (`drainSentences`, gapless playback).
- Any future client, an Electron shell included, uses the same three calls.
- Sentence splitting lives in TypeScript; speech text normalization lives in the backend (04 §6.2).
- The backend cannot schedule synthesis against generation as one plan. Fixed thread budgets
  (02 §6) handle the CPU sharing instead.
- More HTTP requests per turn, all on loopback, so the cost is negligible.

#### Alternatives considered

- **One duplex WebSocket where the backend runs the whole turn** and pushes audio. More control
  over scheduling, but a custom binary protocol that is harder to build, debug and test.
  Reconsider if M1 measurements show the CPU sharing needs joint scheduling.
- **Audio inside the SSE stream** (base64 clips as events). Inflates every clip by a third and
  mixes two concerns in one stream.

### ADR-0007 · One backend process; PDF parsing runs in a worker process

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

Each laptop has one student at a time. The backend holds state that must be shared: the turn gate,
the loaded speech models, open database connections. Ingestion parses untrusted PDFs, which is
CPU-heavy, synchronous, and can crash or hang on a malformed file. The POC ran parsing in a thread
(`asyncio.to_thread`), which can be neither killed nor isolated.

#### Decision

- tutor-api runs as **one uvicorn worker**. All services are in-process and async.
- sherpa-onnx calls run on a small dedicated thread pool; SQLite calls use `asyncio.to_thread`.
- `textbook_ingest.ingest` runs in **one child process per job** (`multiprocessing`, `spawn`) at
  below-normal priority. The parent kills it on timeout (15 minutes) or on cancel.
- Embedding and database writes stay in the API process, which owns the Ollama client, the
  governor and the database connections.

#### Consequences

- One copy of each speech model in memory, and one turn gate that actually works.
- A bad PDF cannot crash or freeze the API.
- Parsing never holds the API's GIL, so answers keep streaming smoothly during ingestion.
- No horizontal scaling. It is not needed for one student on one laptop.
- Spawning a Python child costs about a second per job, which is negligible next to parsing a book.

#### Alternatives considered

- **Several uvicorn workers.** Rejected: each would load its own speech models (memory) and the
  turn gate would no longer be global.
- **A task queue with a broker** (Celery or RQ with Redis). Rejected: more processes and memory on
  a laptop with none to spare, for one job at a time.
- **Threads only** (the POC). Rejected: cannot be killed, and competes with the event loop.

### ADR-0008 · Versioned API with problem+json errors

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

The POC's routes are unversioned (`/api/chat/stream`, `/api/library/documents`). Errors are
`{detail, hint}`, so the UI can only tell errors apart by status code or by parsing English text.
The UI and backend ship together today, but tools and possibly an Electron shell will call the same
API, and the frontend needs typed models that cannot drift from the backend's.

#### Decision

- All routes live under `/api/v1`, except `GET /health`, which the launcher polls.
- The contract is written first in `docs/architecture/openapi.yaml`. CI compares it with the
  schema FastAPI generates (10 §4), and the UI's types are generated from it.
- Errors use `application/problem+json` (RFC 9457) with a stable `code`, a student-readable
  `detail`, an optional `hint`, and the `request_id`. The code list is in 03 §5.
- SSE event names are namespaced (`turn.started`, `answer.delta`, `job.progress`). New fields and
  new event types are additive; clients ignore what they do not know.
- The new repository starts at v1 with no compatibility layer (ADR-0011). The POC keeps its own
  routes; 03 §6 maps them for porting the UI.

#### Consequences

- The UI branches on `code`, never on message text.
- Typed clients, and a contract that cannot silently drift.
- A breaking change needs `/api/v2`, which makes such changes deliberate.
- A one-time migration of the UI's API calls (03 §6).

#### Alternatives considered

- **Keep the POC shapes.** Rejected: no error codes and no contract check.
- **GraphQL.** Rejected: no need for flexible queries, and it complicates streaming.
- **gRPC.** Rejected: poor fit for a browser client without a proxy.

### ADR-0009 · A native launcher and supervisor replaces launch.ps1

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

The POC starts through `AITutor.cmd`, which runs `launch.ps1` in a minimized PowerShell
console with `-ExecutionPolicy Bypass`. The script was written quickly to get the POC onto
laptops, and it worked for that. As a production launcher it has problems (12 §2):

- it depends on PowerShell, which school security policies restrict. Under AppLocker or WDAC
  script rules it runs in Constrained Language Mode and fails at its first .NET call (the mutex);
- the visible console is the app's lifetime. Closing it can leave Ollama and the backend running
  with 2–3 GiB of memory and both ports held;
- children are not tied to the launcher, there is no supervision or restart, and logs grow
  without limit;
- the update, rollback, idle-shutdown and tray behaviour the production design needs (08) has
  nowhere to run.

#### Decision

Replace the script with **`AITutor.exe`**, a small native program in `Program Files\AITutor\bin`:

- a machine-wide single instance with hand-off to the running instance,
- every child process inside a Windows Job Object, so nothing outlives the launcher,
- supervision with one automatic restart, then a clear problem state,
- applying signed updates with rollback before starting the backend,
- a tray icon with status and a menu, instead of a console,
- graceful shutdown on Quit, sign-out, Windows shutdown and idle,
- configuration from the signed payload manifest and an allow-listed site file, instead of
  script parameters and hard-coded values,
- written in **Go**, Authenticode-signed in the release pipeline.

The full specification is [12 Launcher and process supervisor](#12--launcher-and-process-supervisor).

#### Consequences

- No PowerShell at runtime. The tutor starts on machines where PowerShell is blocked or
  constrained.
- No orphaned processes, and memory is returned when the tutor stops.
- Updates, rollback and idle shutdown have an owner.
- A new language (Go) in the repository, limited to one small, stable component. Ollama, already in
  the payload, is a Go program.
- A code-signing certificate is required before rollout (D-8), with weeks of lead time.
- The backend gains two internal routes (`/internal/activity`, `/internal/shutdown`) protected by
  a per-launch token, and one public event stream (`/api/v1/system/events`) that also tells it
  whether the window is open.

#### Alternatives considered

- **Harden the PowerShell script** (signed scripts, `AllSigned`, no bypass). Still breaks under
  Constrained Language Mode, still needs a console or a hidden-window workaround, and Job Objects
  and a tray are awkward from PowerShell. Rejected.
- **A Python supervisor** run by the vendored interpreter (`pythonw.exe` with a tray library).
  One language for the team and no new toolchain. Rejected for now: it cannot update or roll back
  the Python runtime it runs on, the tray libraries add dependencies, and a broken Python install
  would take the launcher down with it. Reasonable fallback if Go is not acceptable to the team.
- **C# / .NET (NativeAOT).** Excellent Windows integration. Rejected for now: a larger toolchain,
  and a bigger binary than Go for the same job. Equally valid if the team has .NET experience.
- **A Windows service** for Ollama and the backend. Rejected: either 2–3 GiB resident from boot on
  shared 8 GB laptops, or trigger-start complexity, plus a privileged service account and
  session-0 isolation from the student's window.
- **A native window shell** (Tauri or another WebView2 host) acting as launcher and window in one.
  Attractive later: a real app window without bundling a browser. Out of scope here because it
  reopens ADR-0001, which chose a Chrome/Edge window.

### ADR-0010 · Engines are providers behind ports, chosen by a profile

**Status:** Proposed · **Date:** 6 Oct 2026

#### Context

The team changes engines often, and will keep doing so. In one month the POC tried qwen2.5:1.5b,
qwen3.5:2b and Sarvam-1 as chat models, nomic-embed-text and bge-m3 for embeddings, browser speech
and sherpa-onnx speech, and two PDF pipelines. Decisions D-1 (chat model) and D-2 (STT model) are
still open, and the LLM engine itself may change: Ollama's qwen3.5 renderer stops its cache being
reused for replayed answers (05 §2), and it loads a vision tower the tutor never uses.

In the POC, engine code is mixed into the services: the turn route calls the Ollama client
directly, retrieval calls sqlite-vec directly, and settings are flat environment variables. Each of
those experiments meant editing product code, and an A/B run meant a branch.

The goal is that swapping the LLM engine, the model, or any part of RAG takes minimal effort and
cannot break the rest of the product.

#### Decision

- **Ports.** Each backend component defines, in its `ports.py`, one Python `Protocol` per
  capability it owns: `ChatModel` and `EmbeddingModel` (llm), `KnowledgeBase` and `VectorIndex`
  with optional `LexicalIndex` and `Reranker` (rag), `DocumentParser` (ingestion), `SpeechToText`
  and `TextToSpeech` (speech), and the repositories (storage). Only component and `common` types,
  and the errors in `common`, cross a port.
- **Providers.** Each engine is a folder in the `providers/` of the component that owns its port
  (`llm/providers/ollama/`), implementing one or more of its ports. The registry finds it by the
  name in the profile; its engine library is an optional extra. Engine-specific options stay in the
  provider.
- **Profiles.** A TOML file names the provider for each port and its settings. One profile per
  deployment target; an A/B experiment is two profiles.
- **One composition root**, `ai_tutor.composition.build(profile)`, used by the API, the corpus
  builder and the evaluations, so all three always run the same wiring.
- **RAG at two levels.** The turn and ingestion services depend only on `KnowledgeBase`. The
  default `ComposedKnowledgeBase` assembles it from the finer ports, so a part can be swapped in
  the profile, and a whole different RAG approach can be swapped by implementing `KnowledgeBase`.
- **Capabilities, not names.** Providers declare what they can do (for example prefix-cache reuse),
  and workflows branch on that.
- **Runtime services.** A provider whose engine runs as its own process describes that process. The
  payload carries the description, and the launcher starts it with no engine-specific code.
- **Conformance kits.** Every port has a test suite in its component's `testing/` package that
  every provider must pass. Each port gets a second implementation early (fakes, and
  `llm/providers/openai_compat` for `ChatModel`).
- **Index manifests** record the embedder, parser and index provider that built each index, and are
  checked against the profile at startup.

The full design is [14 Modularity](#14--modularity-ports-providers-and-profiles).

#### Consequences

- Swapping an engine is one new provider folder that passes its kit, plus a profile change and
  pins. No change to the other components, the API, the UI or the launcher (14 §9).
- Swapping a model on the same engine is a profile change only.
- The corpus build, the evaluations and the app cannot drift, because they share the composition
  root and the profile.
- More folders and one level of indirection compared with the POC. One backend distribution, the
  uv workspace and the Taskfile keep the day-to-day cost low.
- A risk of ports that are too generic (losing useful engine features) or that leak engine details
  (making swaps expensive again). Mitigated by capabilities, per-provider settings, two
  implementations per port, and a rule that a port changes only when two providers need it (R-11).

#### Alternatives considered

- **Keep the POC's structure and add `if` branches per engine.** Rejected: every experiment touches
  product code, and the branches multiply with each engine.
- **A general LLM framework** (LangChain, LlamaIndex) as the abstraction layer. Rejected for the
  core path: large dependency trees on an 8 GB laptop, abstractions that do not expose what the
  latency work needs (prefill timings, cache behaviour, exact prompt layout), and frequent breaking
  changes. A provider may still use such a library internally if it earns its place.
- **Dependency injection without a registry** (constructing providers in a hand-written factory).
  Workable, but every new provider would edit the factory. The registry finds a provider by its
  folder, so adding one edits no central file.
- **Configuration in YAML.** Readable, but needs a third-party parser in `common`. TOML is read by
  the standard library (`tomllib`), which keeps `common` and the components free of dependencies.

### ADR-0011 · A new repository: backend and frontend at the root, the backend split by component

**Status:** Proposed · **Date:** 6 Oct 2026 · **Revised:** layout by component (see the changelog)

#### Context

The POC repository holds a working tutor, but also two months of experiments: several long-lived
branches (multilingual, AI4Bharat STT, Piper variants, latency checks), measurement scripts,
experiment write-ups, and code paths that have been superseded (the old PDF pipeline still sits
next to `textbook-ingest`). Its backend is a single package that mixes HTTP, product rules and
engine code. Restructuring it in place for the modular design (ADR-0010) would mean rewriting most
of it on top of that history, while experiments continue there.

The team expects to replace whole parts of the backend, not only engines: the retrieval approach,
the LLM runtime, the speech stack. Draft 0.1 of this pack organised the new backend by layer: a
`tutor-core` package for every rule and port, and a `providers/` folder for every engine. A change
to one part, such as RAG, then spread across three top-level folders: its port in the core, its
use case in the core's services, and its engine in `providers/`.

#### Decision

- Build the production tutor in a **new repository**. The POC repository stays unchanged as the
  reference implementation and the record of every measurement this pack cites.
- Put **`backend/`** (Python) and **`frontend/`** (React) **at the root**, with `launcher/` (Go),
  `content/`, `packaging/` and `docs/` beside them. Each has its own toolchain and lockfile: a uv
  workspace in `backend/`, pnpm in `frontend/`, a Go module in `launcher/`. A root Taskfile gives
  every job one command on every OS.
- **Organise the backend by component, not by layer.** tutor, rag, ingestion, llm, speech and
  storage each get one folder under `backend/src/ai_tutor/` that holds their ports, workflow,
  providers, conformance kits and tests. `api`, `composition` and `common` sit beside them (07 §2).
  Components meet only at their ports, and import-linter enforces it (07 §4).
- Ship the backend as **one Python distribution**, `ai-tutor-backend`, with an optional extra per
  engine library. `textbook-ingest` and the build tools are separate members of the uv workspace.
- **Port, don't copy.** POC code moves into the new structure module by module, with its tests,
  following the map in 07 §6, fixing the known issues on the way (11 §4).
- The architecture pack lives in the new repository at `docs/architecture/`.

#### Consequences

- Replacing a component, or the engine inside one, stays inside that component's folder. A new RAG
  approach is a new `rag/providers/<approach>/`. Even a rewrite of `rag/` leaves `tutor`,
  `ingestion`, `api`, `frontend` and `launcher` untouched as long as `rag/ports.py` holds
  (07 §3).
- A pull request that touches one component is easy to review and to test: CI path filters run
  that component's tests and kits, the components that import it, and the end-to-end suite.
- Boundaries between components come from import rules, not from package boundaries. They hold
  only because import-linter runs on every pull request.
- The new repository starts clean: CI, import rules and conformance kits from the first commit.
- The ported code keeps its measured behaviour, because it moves with its tests and is re-measured
  with the same evaluation sets and the same 20-question latency set.
- For a while there are two codebases. Experiments may continue in the POC, but anything adopted
  must be ported with its measurement.
- POC history (blame, experiment branches) stays in the old repository. Commit messages there
  remain the place to look for why something was measured.

#### Alternatives considered

- **Restructure the POC repository in place.** Keeps one history, but the restructure touches almost
  every file while experiments continue, and the superseded code and branches come along.
  Rejected.
- **Layer-first layout** (draft 0.1): `packages/tutor-core` for the domain, services and ports, and
  `providers/` for every engine. The dependency direction is easy to see, but every component is
  spread across several top-level folders, so replacing one means edits in each. Rejected in
  favour of one folder per component.
- **One distribution per component and per provider.** Hard package boundaries, but a pyproject,
  a version and a changelog for each of a dozen packages, and namespace packages to share the
  `ai_tutor` name, for a small team that ships everything together. import-linter gives the same
  boundaries in one distribution. Rejected.
- **Separate repositories per component** (each component, web, launcher). Maximum isolation, but
  every cross-cutting change becomes several coordinated pull requests and releases. Rejected for
  the same reason.

### ADR-0012 · Chrome's on-device recognizer first, Sherpa as the fallback

**Status:** Accepted (team decision, 19 Oct 2026) · **Date:** 16 Oct 2026 · Amends ADR-0002 for
speech input

#### Context

ADR-0002 moved speech input to Sherpa in the backend. One reason was that Chrome's on-device
recognizer needs a language pack that school laptops may not have, and testers have since found
it missing on some machines. The team now wants Chrome's recognizer as the first engine, still
fully offline, with Sherpa where Chrome's cannot run. Chrome can now install the pack from the
page (`SpeechRecognition.available()` and `install()`) and hold recognition to the device
(`processLocally`).

Chrome's code, and Chrome 155 on a Mac (16 Oct 2026), show how the pack behaves:

- With `processLocally`, Chrome never falls back to its cloud recognizer: a missing pack is an
  error (`language-not-supported`), not a request to Google's servers.
- Chrome has no Indian English pack. It picks packs by language alone, so `en-IN` gets `en-US`.
- `install()` needs a click or key press while the pack is `downloadable`. It resolves when the
  download ends: 44 s here for 25 MB of engine and 194 MB of pack on disk. It fails offline.
- Chrome reports the pack as `downloadable` to a site until that site calls `install()`, and again
  after every Chrome restart, because Chrome reloads the pack at startup only for Live Caption.
  For a pack already on disk, `install()` returns in about 30 ms, with or without a network.

#### Decision

- The UI dictates with Chrome's on-device recognizer (`processLocally`, `lang` `en-US`) when its
  pack is ready, and with Sherpa otherwise. A browser without `processLocally` always uses Sherpa,
  so no audio goes to a cloud recognizer.
- When the app opens it checks the pack. If the pack needs installing, the student's first click or
  key press installs it: at once for a pack on disk, as a background download when online.
- No dictation waits for a download. A tap on the mic waits at most 1 s for an install it started.
- If Chrome's recognizer will not start, Sherpa takes the same tap. If it fails mid-dictation,
  Sherpa carries on after the words already heard, and Sherpa takes the rest of that page's
  dictations.
- Both engines give `useTranscriber` the same messages (`partial`, then one `final`), so the
  composer does not know which engine ran (04 §5.4).
- The fallback is NeMo Canary-180M-Flash on Sherpa, chosen by the team after trying each approach
  on its own branch: it writes punctuated text and shows the words while the student speaks
  (04 §5.3). Both development and shipped profiles use it.

#### Consequences

- Speech input stays offline with either engine. Chrome's recognizer needs its pack downloaded
  once, while the laptop is online, into the Chrome profile the app runs in. A laptop that is
  never online keeps Sherpa.
- Sherpa stays required. It is the fallback in other browsers, on laptops without the pack, during
  the download, and after a recognizer failure.
- There are two engines to test and to measure. Chrome's recognizer runs in the browser, so its
  utterances are not in the backend's `stt_latency.jsonl`.
- The engines end an utterance differently: Sherpa at a pause, Chrome's recognizer on the second
  tap, after 10 s without new words, or at 30 s.
- The pack is US English. Its word error rate on Indian-accented questions has not been measured;
  run the D-2 test set (04 §5.3) on it before it ships to schools.
- The API is recent and Chrome is not pinned (ADR-0001), so a Chrome update could change it.
  Sherpa keeps speech working if it does.

#### Alternatives considered

- **Sherpa only (ADR-0002).** One engine, the same everywhere. Not chosen: the team wants Chrome's
  recognizer first where it can run offline.
- **Chrome's cloud recognizer when online** (the `fix/stt-whisper` experiment). Rejected: the audio
  goes to Google's servers, and it does not work offline.
- **A button or settings page to install the pack.** Rejected: one more step for students, and the
  pack would still be `downloadable` after every Chrome restart until someone pressed it.

### ADR-0013 · An optional online model: DeepSeek through a Supabase gateway, Ollama as the fallback

**Status:** Accepted in code (`feature/model-switch`); the privacy sign-off (D-10) and the Supabase
plan (D-11) are open · **Date:** 16 Nov 2026 · Amends ADR-0003's "a cloud model: not allowed", 01
§3 and §5.3; replaces the recommendation in `docs/architecture/LLM Online Gateway Options.md`

#### Context

qwen3.5:2b on a laptop's CPU is the best model that fits (D-1), and it answers less well than a
large model. Many laptops have internet at least some of the time. The 28 Oct 2026 eval graded
DeepSeek 2.0/2.0 for correctness and groundedness against 1.8 for Ollama's prompt, though that eval
called DeepSeek directly, not through the gateway. The DeepSeek key cannot ship in the installer:
anyone with a copy could read it.

`LLM Online Gateway Options.md` compared Cloudflare Workers and Supabase for the gateway and
recommended Cloudflare, unless the Supabase project is on a paid plan and per-laptop usage tables
are wanted from the start.

#### Decision

- **The chat model is `hybrid`** (`llm/providers/hybrid`): DeepSeek through the gateway first,
  Ollama otherwise. Any failure before the first word, including an answer with no words, makes
  Ollama answer the same question. The online model is then skipped for as long as the failure
  says, or 60 s. A gap of more than 10 s between words ends an online answer.
- **The gateway is two Supabase Edge Functions** (`supabase/`, in a project of its own, not
  Ella's): `tutor-enroll` registers laptops and checks tokens, `tutor-llm` relays to DeepSeek. A
  Postgres database is what made Supabase the choice: an answer's tokens are reserved and its
  limits checked in one atomic call, and usage per laptop and per day is plain SQL.
- **Laptops register themselves**, under the computer's name and a hash of Windows' MachineGuid.
  There are no accounts and no school codes: anyone with the installer can register. The token
  says only that a laptop registered, so cost is bounded by limits, not by who may call (T18).
- **The launcher registers in the background**, checks its token once a day, and registers again
  when the gateway's URL changes or the token is refused.
- **Requests are the same in development and production:** the profile sends `thinking =
  "disabled"`, and the gateway enforces its own model, thinking setting and `max_tokens` whatever
  is sent.

#### Consequences

- The product still works fully offline. With internet, it makes network calls at runtime, and
  students' questions leave the laptop (09 §4.1, T20–T22). This needs leadership's sign-off before
  release (D-10). The installer says where questions go before installing.
- The gateway project must be on Supabase Pro (D-11): a Free project pauses after a week of low
  activity, and every laptop would answer with Ollama until someone restores it.
- Rate limits are ours to build and to keep working (`supabase/migrations`), where Cloudflare's AI
  Gateway would have given some of them.
- Someone must own the gateway: the DeepSeek account and its alert, the limits, registrations,
  and turning laptops off.
- Per-school or per-organisation codes (the review's D6) wait until there are organisations to
  give them to. They would replace per-IP limits and allow per-organisation reports.

#### Alternatives considered

- **Cloudflare Workers and AI Gateway** (the earlier recommendation). Always on, cheaper, with
  rate limiting built in. Not chosen: no database for atomic reservations and per-laptop usage,
  and a platform new to the team. Laptops know only a URL, so moving later is a configuration
  change and a new registration (the launcher re-registers when the URL changes).
- **The DeepSeek key in the installer.** Rejected: anyone could read it and spend the balance.
- **Ollama only.** Kept as the fallback, and as the whole product for a laptop that never has
  internet or is never registered.

## Architecture pack changelog

Versions follow the rules in [README § Working on this pack](#working-on-this-pack): 0.x
while any document is a draft, 1.0 when everything is reviewed.

### Unreleased

Add a line here in every pull request that changes the pack: the document, what changed, and why.

- **03 and openapi.yaml · Guardrails on the answer stream.** New events `support.card`,
  `personal_details.noted` and `answer.withdrawn`, and `guardrail` and `support_card` on turns,
  for the guardrails in `docs/architecture/Guardrails for Online Answers.md` (Phase 0). A crisis
  message gets a support card and no model; a sentence that fails the output check, or a
  refusal by DeepSeek, withdraws the answer; a refusal is never retried on Ollama. The turn CSV
  gains `guardrail_in` and `guardrail_out` (15 §4.2), labels only.

- **ADR-0013, new: an optional online model.** DeepSeek answers through a Supabase gateway when the
  laptop has internet, and Ollama otherwise. 01 §1, §3 and §5.3 no longer say "no network at
  runtime"; ADR-0003's "a cloud model: not allowed" is amended. 09 has threats T17–T23 (the
  DeepSeek key, abuse of the gateway, a laptop's token, questions in transit and at DeepSeek,
  what the gateway stores, the gateway being down), four new rows in §4.1, and a changed §4.3.
  11 §5 has D-10 (the privacy sign-off, a release blocker) and D-11 (the Supabase plan), and §6
  has R-12. The code had moved past the docs, which still said "no network call at runtime".

- **08 §9 · Test builds install per user, and download the models on the first start.** Setup
  now needs no administrator rights: the program goes in `%LOCALAPPDATA%\Programs\AITutor-Test`,
  and data, logs and models in `%LOCALAPPDATA%\AITutor-Test`. The VC++ runtime DLLs ship beside
  `python.exe` instead of through vc_redist. The installer is one `.exe` that carries the program
  and the textbook library but no models. On the first start the launcher downloads them (about
  2.5 GB) from their pinned sources, resumably and SHA-256 checked, like Ella Desktop's model
  delivery. Setup runs silently from a script, with exit codes and an optional background
  download. The variants are now online and lite; full is gone. §9.1–§9.5, §9.7, §9.9 and §9.10
  changed. 01 §3's "no model downloads" now reads as a one-time download, because a 2.9 GB
  installer that needed an administrator kept the AI Tutor off laptops.

- **ADR-0012 accepted, with Canary as the fallback; 04 §5.3 Canary, new.** The team chose the
  hybrid: Chrome's on-device recognizer first, NeMo Canary-180M-Flash in the backend otherwise.
  04 §5.3 describes Canary and its live text, and the components table names it. §5.4 says which
  model Sherpa runs and how long the UI
  waits for the final after a tap. ADR-0012's status and decision changed.
- **ADR-0012, new: Chrome's on-device recognizer first, Sherpa as the fallback.** Speech input
  uses Chrome's recognizer when its language pack is ready, installs the pack on the student's
  first click, and falls back to Sherpa. 04 has a new §5.4 and two new failure rows, and its goals
  and components table changed. The POC table in 01 §9 changed, and ADR-0002 points to ADR-0012.
- **08 §9 · Test builds as built, new.** Describes the Windows test installer as implemented, with
  diagrams: the payload build and its pins, the CI workflow, the full and lite variants, Setup's
  screens and steps, the installed folders beside the POC, the shipped textbook library and the
  guards against a stale `-wal` file, the interim launcher's start and stop and the environment it
  sets, what tutor-api does for a packaged build, and a table of where test builds differ from
  the target in 08 §1–§8 and 12. 01 §6, 02 §8, 07 §2, 08 §6, 12 (intro, §4, §7) and the glossary
  now point to it or say what is built today.
- **07 · Windows test installer.** `packaging/installer/` now holds an Inno Setup installer
  (one screen, then install) instead of the WiX MSI, for test builds on the reference laptop. An
  interim Python launcher stands in for `AITutor.exe` (12) until it exists. The payload comes
  from `backend/tools/payload/build_payload.py` and `packaging/pins/runtime.json`. Unlike 08 §2,
  the app code sits in Program Files, because nothing updates it in place yet, and test builds
  install to `AITutor-Test` folders beside the POC. A lite variant brings no Ollama, chat model
  or E5: it reuses the ones on the laptop, found at the POC's and an earlier test build's paths
  or browsed to at install. tutor-api gains `GET /health`, serves the built UI from `WEB_DIR`,
  hides `/docs` when `PACKAGED`, and keeps profiles and chats in the writable data folder by
  setting `AITUTOR_TUTOR_DB_PATH` (02 §8, 03 §1). `GET /api/v1/system/info` now answers, and the
  welcome screen and the chat sidebar show its `app_version`, which a test build gives with the
  commit it was built from. Until the curated library exists, test builds also carry a textbook
  library, a release file pinned in `packaging/pins/content.json`, which Setup installs as the
  student library on a laptop that has none, or when the tester chooses to replace it.
- **15 · Logging and measurement, new.** Designs logging for investigation and for evaluation
  numbers: the JSON event log with context ids and an event catalogue, one turn record per turn
  (cancelled and failed included) written to both the log and `turns-backend.csv`, the new CSV
  columns, the UI's turn clock, the report rules for p50 and p90, an investigation playbook, and
  privacy and cost rules. 02 §10 now points to it, and 08 §6 refers to it. The glossary's "First
  audio" now matches 01 §5.1. Where the code lives goes into 07 later.
- **15 · Logging and measurement, backend half implemented** for the turn and its LLM call
  (15 §10, rows 1–7). The doc now matches the code where details settled: `levels` is a
  comma-separated string, logging is configured in the app's lifespan, `history_msgs` is always 0,
  the machine is read as a turn starts, and engine lines are logged by length in every build.
  02 §8 lists `AITUTOR_RUN_LABEL`.
- **Repository restructured by component.** Changed 07, 02 §1–§3, 14 and ADR-0010; rewrote and
  retitled ADR-0011; updated paths in the README, 01, 03–06, 08 and 10–13.
  - `backend/` and `frontend/` sit at the root, with `launcher/` beside them.
  - The backend is organised by component: tutor, rag, ingestion, llm, speech and storage. Each
    folder owns its ports, workflow, providers, kits and tests, so replacing a component, or the
    engine inside one, stays inside that folder.
  - This replaces the layer-first `tutor-core` + `providers/` layout of 0.1.
  - The registry now finds providers by folder name instead of entry points.
  - The backend ships as one distribution with an extra per engine library.
  - The TTS provider name in the profile is now `sherpa`.

### 0.1, initial draft (6 Oct 2026)

First version, written from the POC code, its measured experiments, and the team's decisions of
5–6 Oct 2026, for a new production repository. For review by the whole team.

- 01–11: solution overview, backend design, API design, speech pipeline, RAG and ingestion, data
  model, project structure, deployment and operations, security and privacy, quality and testing,
  delivery plan.
- 12: launcher and process supervisor. Explains why `packaging/windows/launch.ps1` is not
  production-grade and specifies `AITutor.exe` as its replacement.
- 13: reference for the `textbook-ingest` library that cleans and chunks every PDF.
- 14: modularity. Ports, providers and profiles so the LLM engine, the model and every part of RAG
  can be swapped with a new package and a configuration change. Includes swap playbooks and
  conformance kits.
- 07: project structure for the new repository: a uv, pnpm and Go workspace with `tutor-core`,
  one package per provider, profiles and tools, plus the map of where the POC's code goes.
- `openapi.yaml`: the v1 API contract, including the system event stream used for readiness and
  window presence.
- ADR-0001 and ADR-0002 record decisions the team has taken. ADR-0003 to ADR-0011 are proposals
  for review.

## API contract (openapi.yaml)

The machine-readable contract (OpenAPI 3.1) described in [03 · API design](#03--api-design). In the repository it belongs at `docs/architecture/openapi.yaml`, where CI checks the backend against it.

```yaml
openapi: 3.1.0
info:
  title: AI Tutor API
  version: 1.0.0-draft
  summary: Local API between the AI Tutor window and the tutor-api backend.
  description: |
    Every endpoint is served on the loopback interface only, by the same process that serves the UI.
    Design-first contract: the FastAPI app must match this file (see docs/architecture/03-api-design.md §7).

    Two parts of the API are not fully expressible in OpenAPI and are specified in 03-api-design.md:
    - the Server-Sent Event streams (event names and payloads are listed under `x-sse-events` on each operation),
    - the WebSocket `/api/v1/speech/stt/stream` (see `x-websockets` at the bottom of this file).

    Errors are `application/problem+json` with a stable `code`.
servers:
  - url: http://127.0.0.1:8756
    description: Packaged build
  - url: http://localhost:8000
    description: Development
tags:
  - name: system
  - name: sessions
  - name: turns
  - name: speech
  - name: library
  - name: telemetry
  - name: dev
    description: Development builds only. Return 404 when PACKAGED=true.

paths:
  /health:
    get:
      tags: [system]
      operationId: getHealth
      summary: Process is up
      description: Unversioned on purpose; the launcher polls it. Says nothing about models.
      responses:
        '200':
          description: The process is serving requests.
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Health' }

  /api/v1/ready:
    get:
      tags: [system]
      operationId: getReady
      summary: Per-component readiness
      description: |
        `ready` is true when the chat model, the embedding model and the library are ready.
        Speech components can be `degraded` or `unavailable` while `ready` is true: the tutor then works by text only.
      responses:
        '200':
          description: Ready to answer questions.
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Readiness' }
        '503':
          description: Not ready yet, or a required component is unavailable. Same body.
          headers:
            Retry-After: { $ref: '#/components/headers/RetryAfter' }
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Readiness' }

  /api/v1/system/info:
    get:
      tags: [system]
      operationId: getSystemInfo
      summary: Versions of the app, payload, corpus and models
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/SystemInfo' }

  /api/v1/system/events:
    get:
      tags: [system]
      operationId: streamSystemEvents
      summary: Readiness changes and shutdown notices, as Server-Sent Events
      description: |
        The UI opens this stream when the window loads and keeps it open. The first event is the current
        readiness. The backend counts open streams to know whether a window is open; the launcher's idle
        shutdown depends on it (12-launcher.md §7). Reconnect after 2 s if the stream drops.
      responses:
        '200':
          description: SSE stream
          content:
            text/event-stream:
              schema: { type: string }
      x-sse-events:
        readiness.changed: { $ref: '#/components/schemas/Readiness' }
        shutdown.pending: { $ref: '#/components/schemas/ShutdownPendingEvent' }

  /api/v1/sessions:
    post:
      tags: [sessions]
      operationId: createSession
      summary: Start a session
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/SessionCreate' }
      responses:
        '201':
          description: Created
          headers:
            Location:
              schema: { type: string }
              description: /api/v1/sessions/{session_id}
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Session' }
        '422': { $ref: '#/components/responses/ValidationFailed' }
    get:
      tags: [sessions]
      operationId: listSessions
      summary: Recent sessions on this laptop, newest first
      parameters:
        - $ref: '#/components/parameters/Limit'
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/SessionList' }
    delete:
      tags: [sessions]
      operationId: clearSessions
      summary: Clear all history on this laptop
      description: Deletes every session and turn. Used by the "Clear history" control for shared laptops.
      responses:
        '204': { description: Cleared }

  /api/v1/sessions/{session_id}:
    parameters:
      - $ref: '#/components/parameters/SessionId'
    get:
      tags: [sessions]
      operationId: getSession
      summary: One session
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Session' }
        '404': { $ref: '#/components/responses/NotFound' }
    patch:
      tags: [sessions]
      operationId: updateSession
      summary: Change the grade or subject
      description: Takes effect from the next turn. History is kept.
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/SessionUpdate' }
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Session' }
        '404': { $ref: '#/components/responses/NotFound' }
        '422': { $ref: '#/components/responses/ValidationFailed' }
    delete:
      tags: [sessions]
      operationId: deleteSession
      summary: Delete a session and its turns
      responses:
        '204': { description: Deleted }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/sessions/{session_id}/turns:
    parameters:
      - $ref: '#/components/parameters/SessionId'
    post:
      tags: [turns]
      operationId: createTurn
      summary: Ask a question
      description: |
        Streams the answer as Server-Sent Events when `Accept: text/event-stream` (the default).
        Returns the finished turn as JSON when `Accept: application/json`.
        Abort the request to cancel; the backend stops generation and records the turn as `cancelled`.
        Only one turn runs at a time on a laptop.
        (OpenAPI ignores `Accept` as a declared parameter, so the negotiation is described here and by the two response media types.)
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/TurnCreate' }
      responses:
        '200':
          description: The answer stream, or the finished turn.
          content:
            text/event-stream:
              schema:
                type: string
                description: SSE stream. See x-sse-events for the event names and their `data` schemas.
            application/json:
              schema: { $ref: '#/components/schemas/Turn' }
        '404': { $ref: '#/components/responses/NotFound' }
        '409': { $ref: '#/components/responses/Conflict' }
        '422': { $ref: '#/components/responses/ValidationFailed' }
        '503': { $ref: '#/components/responses/ServiceUnavailable' }
      x-sse-events:
        turn.started: { $ref: '#/components/schemas/TurnStartedEvent' }
        retrieval.completed: { $ref: '#/components/schemas/RetrievalCompletedEvent' }
        answer.delta: { $ref: '#/components/schemas/AnswerDeltaEvent' }
        answer.completed: { $ref: '#/components/schemas/AnswerCompletedEvent' }
        error: { $ref: '#/components/schemas/Problem' }
    get:
      tags: [turns]
      operationId: listTurns
      summary: The session's turns, oldest first
      parameters:
        - $ref: '#/components/parameters/Limit'
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/TurnList' }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/sessions/{session_id}/turns/{turn_id}:
    parameters:
      - $ref: '#/components/parameters/SessionId'
      - $ref: '#/components/parameters/TurnId'
    get:
      tags: [turns]
      operationId: getTurn
      summary: One turn
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Turn' }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/speech/stt:
    post:
      tags: [speech]
      operationId: transcribeClip
      summary: Transcribe one WAV clip
      description: For tests and as a fallback. The UI normally streams through the WebSocket (x-websockets).
      requestBody:
        required: true
        content:
          multipart/form-data:
            schema:
              type: object
              required: [audio]
              properties:
                audio:
                  type: string
                  format: binary
                  description: WAV, 16 kHz, mono, 16-bit PCM, at most 30 s.
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Transcript' }
        '400': { $ref: '#/components/responses/BadRequest' }
        '503': { $ref: '#/components/responses/ServiceUnavailable' }

  /api/v1/speech/tts:
    post:
      tags: [speech]
      operationId: synthesize
      summary: Synthesize one sentence
      description: |
        Send one sentence at a time, already split by the UI. The backend normalizes the text for speech
        (numbers, units, formulas, symbols) before synthesis; see 04-speech-pipeline.md §6.
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/TtsRequest' }
      responses:
        '200':
          description: WAV audio, mono, 16-bit PCM, at the voice's sample rate (22050 Hz for the default voice).
          headers:
            X-Audio-Duration-Ms:
              schema: { type: integer }
            X-Synthesis-Ms:
              schema: { type: integer }
          content:
            audio/wav:
              schema: { type: string, format: binary }
        '422': { $ref: '#/components/responses/ValidationFailed' }
        '503': { $ref: '#/components/responses/ServiceUnavailable' }

  /api/v1/speech/voices:
    get:
      tags: [speech]
      operationId: listVoices
      summary: Available voices
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/VoiceList' }

  /api/v1/library/catalog:
    get:
      tags: [library]
      operationId: getCatalog
      summary: Grades and subjects with book counts, for the pickers
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Catalog' }

  /api/v1/library/books:
    get:
      tags: [library]
      operationId: listBooks
      summary: Books in both libraries
      parameters:
        - name: grade
          in: query
          schema: { $ref: '#/components/schemas/Grade' }
        - name: subject
          in: query
          schema: { type: string }
        - name: library
          in: query
          schema: { $ref: '#/components/schemas/LibraryName' }
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/BookList' }
    post:
      tags: [library]
      operationId: uploadBook
      summary: Upload a textbook PDF and start ingestion
      description: |
        Returns 202 with a job. The book appears in listings with status `ingesting` and becomes searchable
        only when the job is `done`. Duplicates are detected by SHA-256 across both libraries.
      requestBody:
        required: true
        content:
          multipart/form-data:
            schema: { $ref: '#/components/schemas/BookUpload' }
      responses:
        '202':
          description: Accepted, ingestion queued.
          headers:
            Location:
              schema: { type: string }
              description: /api/v1/library/jobs/{job_id}
          content:
            application/json:
              schema: { $ref: '#/components/schemas/JobAccepted' }
        '409': { $ref: '#/components/responses/Conflict' }
        '413': { $ref: '#/components/responses/PayloadTooLarge' }
        '415': { $ref: '#/components/responses/UnsupportedMediaType' }
        '422': { $ref: '#/components/responses/ValidationFailed' }
        '503': { $ref: '#/components/responses/ServiceUnavailable' }

  /api/v1/library/books/{book_id}:
    parameters:
      - $ref: '#/components/parameters/BookId'
    get:
      tags: [library]
      operationId: getBook
      summary: One book
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Book' }
        '404': { $ref: '#/components/responses/NotFound' }
    delete:
      tags: [library]
      operationId: deleteBook
      summary: Remove a student book
      description: Curated books cannot be deleted (403 BOOK_READ_ONLY).
      responses:
        '204': { description: Deleted }
        '403': { $ref: '#/components/responses/Forbidden' }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/library/jobs:
    get:
      tags: [library]
      operationId: listJobs
      summary: Ingestion jobs, newest first
      parameters:
        - name: status
          in: query
          schema:
            type: string
            enum: [active, finished, all]
            default: all
        - $ref: '#/components/parameters/Limit'
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/JobList' }

  /api/v1/library/jobs/{job_id}:
    parameters:
      - $ref: '#/components/parameters/JobId'
    get:
      tags: [library]
      operationId: getJob
      summary: One job
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Job' }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/library/jobs/{job_id}/events:
    parameters:
      - $ref: '#/components/parameters/JobId'
    get:
      tags: [library]
      operationId: streamJobEvents
      summary: Job progress as Server-Sent Events
      description: First event is the current snapshot. The stream closes after a terminal event.
      responses:
        '200':
          description: SSE stream
          content:
            text/event-stream:
              schema: { type: string }
        '404': { $ref: '#/components/responses/NotFound' }
      x-sse-events:
        job.progress: { $ref: '#/components/schemas/Job' }
        job.completed: { $ref: '#/components/schemas/Job' }
        job.failed: { $ref: '#/components/schemas/Job' }
        job.cancelled: { $ref: '#/components/schemas/Job' }

  /api/v1/library/jobs/{job_id}/cancel:
    parameters:
      - $ref: '#/components/parameters/JobId'
    post:
      tags: [library]
      operationId: cancelJob
      summary: Cancel a queued or running job
      description: The partial book is rolled back. Returns the job as it is now; it reaches `cancelled` shortly after.
      responses:
        '202':
          description: Cancellation requested
          content:
            application/json:
              schema: { $ref: '#/components/schemas/Job' }
        '404': { $ref: '#/components/responses/NotFound' }
        '409': { $ref: '#/components/responses/Conflict' }

  /api/v1/telemetry/turns:
    post:
      tags: [telemetry]
      operationId: recordClientTimings
      summary: UI-side timings for one turn
      description: Appended to logs/turns-frontend.csv. Timings only, never question or answer text.
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/ClientTurnTimings' }
      responses:
        '204': { description: Recorded }
        '422': { $ref: '#/components/responses/ValidationFailed' }

  /api/v1/dev/search:
    post:
      tags: [dev]
      operationId: devSearch
      summary: Search the libraries directly
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: '#/components/schemas/DevSearchRequest' }
      responses:
        '200':
          description: OK
          content:
            application/json:
              schema: { $ref: '#/components/schemas/DevSearchResponse' }
        '404': { $ref: '#/components/responses/NotFound' }

  /api/v1/dev/groundedness/{turn_id}:
    parameters:
      - $ref: '#/components/parameters/TurnId'
    post:
      tags: [dev]
      operationId: devGradeTurn
      summary: Grade a gold-set turn claim by claim
      responses:
        '200':
          description: Grading report (shape owned by the groundedness harness)
          content:
            application/json:
              schema: { type: object, additionalProperties: true }
        '404': { $ref: '#/components/responses/NotFound' }

components:
  parameters:
    SessionId:
      name: session_id
      in: path
      required: true
      schema: { $ref: '#/components/schemas/HexId' }
    TurnId:
      name: turn_id
      in: path
      required: true
      schema: { $ref: '#/components/schemas/HexId' }
    JobId:
      name: job_id
      in: path
      required: true
      schema: { $ref: '#/components/schemas/HexId' }
    BookId:
      name: book_id
      in: path
      required: true
      schema: { $ref: '#/components/schemas/BookId' }
    Limit:
      name: limit
      in: query
      schema: { type: integer, minimum: 1, maximum: 100, default: 50 }

  headers:
    RetryAfter:
      description: Seconds to wait before retrying.
      schema: { type: integer }
    RequestId:
      description: Echo of the request's X-Request-ID, or a generated one.
      schema: { type: string }

  responses:
    BadRequest:
      description: The request body could not be used.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    Forbidden:
      description: Not allowed (for example BOOK_READ_ONLY, CROSS_SITE_REJECTED).
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    NotFound:
      description: Unknown id.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    Conflict:
      description: TURN_IN_PROGRESS, BOOK_DUPLICATE or JOB_NOT_CANCELLABLE.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    PayloadTooLarge:
      description: UPLOAD_TOO_LARGE.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    UnsupportedMediaType:
      description: UNSUPPORTED_MEDIA_TYPE.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    ValidationFailed:
      description: VALIDATION_FAILED, with the failing fields in `errors`.
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }
    ServiceUnavailable:
      description: A required component is not available (LLM_UNAVAILABLE, LLM_LOADING, LIBRARY_UNAVAILABLE, STT_UNAVAILABLE, TTS_UNAVAILABLE).
      headers:
        Retry-After: { $ref: '#/components/headers/RetryAfter' }
      content:
        application/problem+json:
          schema: { $ref: '#/components/schemas/Problem' }

  schemas:
    HexId:
      type: string
      pattern: '^[0-9a-f]{32}$'
      examples: ['5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e']
    BookId:
      type: string
      pattern: '^(cbse-[0-9]{4}-g(8|9|10|11|12)-[a-z0-9-]+|s-[0-9a-f]{12})$'
      description: Curated books use a catalog key; student books use "s-" and 12 hex characters of the PDF's SHA-256.
      examples: ['cbse-2026-g10-science', 's-3fa94c0be21d']
    Grade:
      type: integer
      minimum: 8
      maximum: 12
      description: CBSE class. v1 serves Classes 8 to 12.
    LibraryName:
      type: string
      enum: [curated, student]
    Timestamp:
      type: string
      format: date-time
      examples: ['2026-10-06T09:14:03Z']

    Problem:
      type: object
      required: [type, title, status, code, detail]
      properties:
        type: { type: string, examples: ['urn:ai-tutor:error:book-duplicate'] }
        title: { type: string }
        status: { type: integer }
        code:
          type: string
          description: Stable machine-readable code. See 03-api-design.md §5 for the list.
          examples: [BOOK_DUPLICATE]
        detail: { type: string, description: Written for a student or teacher. }
        hint: { type: [string, 'null'], description: What to do about it. }
        request_id: { type: string }
        errors:
          type: array
          description: Present for VALIDATION_FAILED.
          items:
            type: object
            required: [field, message]
            properties:
              field: { type: string }
              message: { type: string }

    Health:
      type: object
      required: [status, version]
      properties:
        status: { type: string, const: ok }
        version: { type: string, examples: ['1.0.0'] }

    ComponentStatus:
      type: object
      required: [status]
      properties:
        status:
          type: string
          enum: [loading, ready, degraded, unavailable]
        model: { type: [string, 'null'] }
        detail: { type: [string, 'null'] }
        hint: { type: [string, 'null'] }

    LibraryStatus:
      allOf:
        - $ref: '#/components/schemas/ComponentStatus'
        - type: object
          properties:
            curated_books: { type: integer }
            student_books: { type: integer }
            chunks: { type: integer }
            corpus_version: { type: [string, 'null'], examples: ['cbse-2026.1'] }

    Readiness:
      type: object
      required: [ready, components]
      properties:
        ready: { type: boolean }
        components:
          type: object
          required: [llm, embedder, stt, tts, library]
          properties:
            llm: { $ref: '#/components/schemas/ComponentStatus' }
            embedder: { $ref: '#/components/schemas/ComponentStatus' }
            stt: { $ref: '#/components/schemas/ComponentStatus' }
            tts: { $ref: '#/components/schemas/ComponentStatus' }
            library: { $ref: '#/components/schemas/LibraryStatus' }

    ShutdownPendingEvent:
      type: object
      required: [reason, seconds]
      properties:
        reason:
          type: string
          enum: [idle, update, quit, signout]
        seconds: { type: integer, minimum: 0, description: Seconds until the backend stops. }

    SystemInfo:
      type: object
      required: [app_version, api_version, packaged, models]
      properties:
        app_version: { type: string }
        api_version: { type: string, const: v1 }
        payload_version: { type: [string, 'null'] }
        corpus_version: { type: [string, 'null'] }
        ollama_version: { type: [string, 'null'] }
        packaged: { type: boolean }
        models:
          type: object
          properties:
            llm: { type: string }
            embedder: { type: string }
            stt: { type: [string, 'null'] }
            tts_voice: { type: [string, 'null'] }

    Profile:
      type: object
      required: [grade, subject]
      properties:
        grade: { $ref: '#/components/schemas/Grade' }
        subject:
          type: string
          description: Subject id from the catalog.
          examples: [science]
        display_name:
          type: [string, 'null']
          maxLength: 40
          description: Shown on screen only. Optional.

    SessionCreate:
      type: object
      required: [profile]
      properties:
        profile: { $ref: '#/components/schemas/Profile' }

    SessionUpdate:
      type: object
      required: [profile]
      properties:
        profile: { $ref: '#/components/schemas/Profile' }

    Session:
      type: object
      required: [session_id, profile, language, turn_count, created_at, updated_at]
      properties:
        session_id: { $ref: '#/components/schemas/HexId' }
        profile: { $ref: '#/components/schemas/Profile' }
        language: { type: string, const: en-IN }
        turn_count: { type: integer }
        preview: { type: [string, 'null'], description: First question, truncated. }
        created_at: { $ref: '#/components/schemas/Timestamp' }
        updated_at: { $ref: '#/components/schemas/Timestamp' }

    SessionList:
      type: object
      required: [sessions]
      properties:
        sessions:
          type: array
          items: { $ref: '#/components/schemas/Session' }

    TurnCreate:
      type: object
      required: [question]
      properties:
        question: { type: string, minLength: 1, maxLength: 1000, pattern: '\S' }
        input_mode:
          type: string
          enum: [voice, text]
          default: text

    Source:
      type: object
      required: [book_id, title, grade, subject, heading, page_start, page_end, library, distance]
      properties:
        book_id: { $ref: '#/components/schemas/BookId' }
        title: { type: string }
        grade: { $ref: '#/components/schemas/Grade' }
        subject: { type: string }
        chapter: { type: [string, 'null'] }
        heading: { type: string }
        page_start: { type: integer }
        page_end: { type: integer }
        library: { $ref: '#/components/schemas/LibraryName' }
        distance: { type: number, description: Cosine distance; lower is closer. }

    Usage:
      type: object
      properties:
        prompt_tokens: { type: integer }
        completion_tokens: { type: integer }

    TurnTimings:
      type: object
      properties:
        retrieval_ms: { type: integer }
        prefill_ms: { type: integer }
        ttft_ms: { type: integer }
        total_ms: { type: integer }

    Turn:
      type: object
      required: [turn_id, session_id, seq, question, input_mode, status, sources, model, created_at]
      properties:
        turn_id: { $ref: '#/components/schemas/HexId' }
        session_id: { $ref: '#/components/schemas/HexId' }
        seq: { type: integer, minimum: 1 }
        question: { type: string }
        input_mode: { type: string, enum: [voice, text] }
        status:
          type: string
          enum: [streaming, completed, cancelled, failed]
        answer: { type: [string, 'null'] }
        sources:
          type: array
          items: { $ref: '#/components/schemas/Source' }
        model: { type: string }
        usage:
          oneOf:
            - $ref: '#/components/schemas/Usage'
            - type: 'null'
        timings:
          oneOf:
            - $ref: '#/components/schemas/TurnTimings'
            - type: 'null'
        created_at: { $ref: '#/components/schemas/Timestamp' }
        completed_at:
          oneOf:
            - $ref: '#/components/schemas/Timestamp'
            - type: 'null'

    TurnList:
      type: object
      required: [turns]
      properties:
        turns:
          type: array
          items: { $ref: '#/components/schemas/Turn' }

    TurnStartedEvent:
      type: object
      required: [turn_id, session_id, model, created_at]
      properties:
        turn_id: { $ref: '#/components/schemas/HexId' }
        session_id: { $ref: '#/components/schemas/HexId' }
        model: { type: string }
        created_at: { $ref: '#/components/schemas/Timestamp' }

    RetrievalCompletedEvent:
      type: object
      required: [sources, context_chars, retrieval_ms, follow_up]
      properties:
        sources:
          type: array
          description: Empty when nothing in the textbooks was close enough.
          items: { $ref: '#/components/schemas/Source' }
        context_chars: { type: integer }
        retrieval_ms: { type: integer }
        follow_up: { type: boolean }

    AnswerDeltaEvent:
      type: object
      required: [text]
      properties:
        text: { type: string }

    AnswerCompletedEvent:
      type: object
      required: [turn_id, answer, finish_reason, usage, timings]
      properties:
        turn_id: { $ref: '#/components/schemas/HexId' }
        answer: { type: string }
        finish_reason: { type: string, enum: [stop, length] }
        usage: { $ref: '#/components/schemas/Usage' }
        timings: { $ref: '#/components/schemas/TurnTimings' }

    Transcript:
      type: object
      required: [text, duration_ms, decode_ms, model]
      properties:
        text: { type: string, description: Empty when nothing intelligible was heard. }
        duration_ms: { type: integer }
        decode_ms: { type: integer }
        model: { type: string }

    TtsRequest:
      type: object
      required: [text]
      properties:
        text: { type: string, minLength: 1, maxLength: 600 }
        voice_id: { type: [string, 'null'], description: Defaults to the configured voice. }
        speed: { type: number, minimum: 0.5, maximum: 2.0, default: 1.0 }

    Voice:
      type: object
      required: [voice_id, name, language, sample_rate, default]
      properties:
        voice_id: { type: string, examples: [en_IN-indian_accent_60] }
        name: { type: string }
        language: { type: string, examples: [en-IN] }
        sample_rate: { type: integer, examples: [22050] }
        default: { type: boolean }

    VoiceList:
      type: object
      required: [voices]
      properties:
        voices:
          type: array
          items: { $ref: '#/components/schemas/Voice' }

    Catalog:
      type: object
      required: [board, grades]
      properties:
        board: { type: string, const: CBSE }
        grades:
          type: array
          items:
            type: object
            required: [grade, subjects]
            properties:
              grade: { $ref: '#/components/schemas/Grade' }
              subjects:
                type: array
                items:
                  type: object
                  required: [subject, name, curated_books, student_books]
                  properties:
                    subject: { type: string, examples: [physics] }
                    name: { type: string, examples: [Physics] }
                    curated_books: { type: integer }
                    student_books: { type: integer }

    BookWarning:
      type: object
      required: [code, detail]
      properties:
        code: { type: string, examples: [CHAPTER_SKIPPED] }
        detail: { type: string }

    Book:
      type: object
      required: [book_id, title, grade, subject, library, status, pages, chunk_count, warnings, created_at]
      properties:
        book_id: { $ref: '#/components/schemas/BookId' }
        title: { type: string }
        grade: { $ref: '#/components/schemas/Grade' }
        subject: { type: string }
        part: { type: [integer, 'null'] }
        edition: { type: [string, 'null'] }
        library: { $ref: '#/components/schemas/LibraryName' }
        status: { type: string, enum: [ingesting, active, failed] }
        pages: { type: integer }
        chunk_count: { type: integer }
        warnings:
          type: array
          items: { $ref: '#/components/schemas/BookWarning' }
        created_at: { $ref: '#/components/schemas/Timestamp' }

    BookList:
      type: object
      required: [books]
      properties:
        books:
          type: array
          items: { $ref: '#/components/schemas/Book' }

    BookUpload:
      type: object
      required: [file, grade, subject]
      properties:
        file:
          type: string
          format: binary
          description: PDF, at most 80 MB and 600 pages. Checked by content, not by file name.
        grade: { $ref: '#/components/schemas/Grade' }
        subject: { type: string }
        title: { type: string, maxLength: 120 }

    JobError:
      type: object
      required: [code, detail]
      properties:
        code: { type: string, examples: [BOOK_UNREADABLE] }
        detail: { type: string }
        hint: { type: [string, 'null'] }

    Job:
      type: object
      required: [job_id, filename, title, grade, subject, status, stage_detail, progress, chunks_done, warnings, created_at]
      properties:
        job_id: { $ref: '#/components/schemas/HexId' }
        book_id:
          oneOf:
            - $ref: '#/components/schemas/BookId'
            - type: 'null'
        filename: { type: string }
        title: { type: string }
        grade: { $ref: '#/components/schemas/Grade' }
        subject: { type: string }
        status:
          type: string
          enum: [queued, validating, extracting, embedding, indexing, done, failed, cancelled]
        stage_detail: { type: string, examples: ['Embedding 412 of 730 passages'] }
        progress: { type: number, minimum: 0, maximum: 1 }
        pages: { type: [integer, 'null'] }
        chunks_total: { type: [integer, 'null'] }
        chunks_done: { type: integer }
        paused: { type: boolean, description: True while waiting for a student's turn to finish. }
        warnings:
          type: array
          items: { $ref: '#/components/schemas/BookWarning' }
        error:
          oneOf:
            - $ref: '#/components/schemas/JobError'
            - type: 'null'
        created_at: { $ref: '#/components/schemas/Timestamp' }
        started_at:
          oneOf:
            - $ref: '#/components/schemas/Timestamp'
            - type: 'null'
        finished_at:
          oneOf:
            - $ref: '#/components/schemas/Timestamp'
            - type: 'null'

    JobAccepted:
      type: object
      required: [job]
      properties:
        job: { $ref: '#/components/schemas/Job' }

    JobList:
      type: object
      required: [jobs]
      properties:
        jobs:
          type: array
          items: { $ref: '#/components/schemas/Job' }

    ClientTurnTimings:
      type: object
      required: [turn_id, session_id]
      description: Column names match logs/turns-frontend.csv; never repurpose one.
      properties:
        turn_id: { $ref: '#/components/schemas/HexId' }
        session_id: { $ref: '#/components/schemas/HexId' }
        input_mode: { type: string, enum: [voice, text] }
        stt_final_ms: { type: [integer, 'null'], description: Student stopped speaking to final transcript. }
        ttft_ms: { type: [integer, 'null'], description: Question sent to first token painted. }
        first_sentence_ms: { type: [integer, 'null'] }
        first_audio_ms: { type: [integer, 'null'] }
        full_reply_ms: { type: [integer, 'null'] }
        fully_spoken_ms: { type: [integer, 'null'] }
        answer_chars: { type: [integer, 'null'] }

    DevSearchRequest:
      type: object
      required: [query, grade]
      properties:
        query: { type: string, minLength: 1 }
        grade: { $ref: '#/components/schemas/Grade' }
        subject: { type: [string, 'null'] }
        k: { type: integer, minimum: 1, maximum: 20, default: 5 }

    DevSearchResponse:
      type: object
      required: [hits]
      properties:
        hits:
          type: array
          items:
            allOf:
              - $ref: '#/components/schemas/Source'
              - type: object
                properties:
                  text: { type: string }

x-websockets:
  /api/v1/speech/stt/stream:
    summary: Stream microphone audio for one utterance, receive the transcript.
    spec: docs/architecture/03-api-design.md §4
    client-messages:
      start: { type: start, sample_rate: 16000, language: en }
      audio: binary little-endian 16-bit mono PCM, 20-100 ms per frame, at most 64 KB
      stop: { type: stop }
    server-messages:
      ready: { type: ready, model: string, sample_rate: integer }
      speech_started: { type: speech_started, at_ms: integer }
      partial: { type: partial, text: string }
      final: { type: final, text: string, reason: 'silence | stop | max_length', duration_ms: integer, decode_ms: integer }
      error: { type: error, code: string, detail: string }
    close-codes:
      '1000': normal
      '1008': origin rejected
      '1011': internal error
      '4400': bad start message
      '4503': STT unavailable

## Automatic Update Architecture

This section records the Issue #149 implementation as it exists in the repository. It supplements
the earlier deployment update model in §08.5; it does not imply that the full installation lifecycle
is enabled. Windows is the active implementation target. The macOS supervisor is deferred. Production
release trust is not configured, and package installation remains disabled.

### Architecture overview and status

The launcher coordinates update checks and starts the tutor. `aitutor_updates.py` discovers and
validates release metadata; `aitutor_downloader.py` downloads and stages a package only after the
release path authorizes it. `aitutor_update_engine.py` holds shared installation identity and update
state rules. `aitutor_install.py` implements identity, lock, backup, transaction, and recovery
primitives, but its direct installation path refuses mutation without a trusted platform supervisor.
The Python broker starts the packaged native Windows supervisor. The supervisor validates the V2
handoff and signed pending-release authorization, owns the native installation lock, and currently
performs only a one-shot READY plus STATUS exchange. It returns the installation-disabled status;
it does not execute Inno Setup.

| Component | Responsibility | Dependencies | Platform | Current status |
|---|---|---|---|---|
| `packaging/installer/launcher/aitutor_launcher.py` | CLI, startup and fail-closed pending-install dispatch | updater modules, packaged supervisor broker | Windows and existing launcher platforms | PARTIALLY IMPLEMENTED |
| `packaging/installer/launcher/aitutor_updates.py` | Release discovery, target eligibility and signature policy | manifest schema and configured trust store | Python | IMPLEMENTED; production trust DISABLED |
| `packaging/installer/launcher/aitutor_downloader.py` | Package download, integrity checks and pending sidecar staging | updates, update engine | Python | IMPLEMENTED; installation is separate |
| `packaging/installer/launcher/aitutor_update_engine.py` | Installation identity, state and transaction primitives | filesystem | Python | PARTIALLY IMPLEMENTED |
| `packaging/installer/launcher/aitutor_install.py` | Lock, backup and recovery primitives; guarded install entry | update engine, platform APIs | Python | PARTIALLY IMPLEMENTED; installer execution DISABLED |
| `packaging/installer/launcher/aitutor_supervisor_broker.py` | Authenticated V2 request, KDF and READY/STATUS transport | Windows inherited anonymous pipes | Windows | PARTIALLY IMPLEMENTED; one-shot exchange |
| `packaging/installer/native/common/aitutor_release_auth.cpp` | Native signed-release verification | libsodium, JSON | Windows native | IMPLEMENTED; production trust unconfigured |
| `packaging/installer/native/windows/aitutor_supervisor.cpp` | Lock ownership, process checks, authorization and broker exchange | common native auth, Win32, libsodium | Windows | PARTIALLY IMPLEMENTED; install DISABLED |
| `packaging/installer/native/common/CMakeLists.txt` | Native production/test build targets | CMake, vcpkg dependencies | Windows | IMPLEMENTED |
| `packaging/installer/native/windows/build.ps1` | MSVC build wrapper | CMake, MSVC, vcpkg | Windows | IMPLEMENTED; CI execution required |
| `packaging/installer/tools/publish_signed_releases.py` | Prepare and verify signed release assets; activate verified release rows as the final step | release manifest/signing inputs, `cryptography`, configured Supabase project host | Release tooling | IMPLEMENTED IN SOURCE; protected environment setup and live Supabase validation pending; Windows/macOS installation lifecycle remains disabled |
| `supabase/functions/tutor-release/index.ts` | Read-only release discovery endpoint | Supabase runtime and update tables | Supabase | IMPLEMENTED IN SOURCE; deployment and project policy validation pending |
| `supabase/migrations/20261222120000_tutor_updates.sql` | Release metadata schema | Supabase database | Supabase | IMPLEMENTED as migration source |
| `packaging/macos/native/aitutor_macos_supervisor.swift` | macOS lock/supervisor counterpart | Swift and macOS APIs | macOS | DEFERRED; not current target |

### Update lifecycle

The code has release-check, eligibility, download, signature, package-integrity and staging pieces.
The requested six-hour schedule, fifteen-minute retry, automatic-update preference, and complete
manual UI flow are not established by the files listed above and must not be inferred from the
presence of downloader APIs. Rollout eligibility is checked in the release path where the signed
manifest supplies rollout information. A download is verified against signed package size and SHA-256
and staged with sidecar metadata. The launcher does not yet install that package.

```mermaid
flowchart TD
  A[Launcher startup or manual check] --> B[Release discovery]
  B --> C{Trust configured and signature valid?}
  C -->|No| X[Fail closed; tutor remains usable]
  C -->|Yes| D[Check channel, platform, architecture, variant and version]
  D --> E{Eligible including rollout?}
  E -->|No| N[No update]
  E -->|Yes| F[Download in background]
  F --> G[Check signed size and SHA-256]
  G -->|Fail| X
  G -->|Pass| H[Stage package and authenticated sidecar]
  H --> I[Pending install command]
  I --> J[Currently disabled; returns failure]
```

```mermaid
sequenceDiagram
  participant L as Python launcher
  participant U as Update checker
  participant S as Supabase release endpoint
  participant D as Downloader
  participant T as Trust verifier
  L->>U: startup/manual check
  U->>S: request eligible release metadata
  S-->>U: signed release envelope
  U->>T: verify envelope and release policy
  T-->>U: authorized or fail closed
  U->>D: eligible signed package metadata
  D->>S: HTTPS package request
  S-->>D: package bytes
  D->>D: verify size and SHA-256; stage sidecar
  D-->>L: pending package (no install)
```

```mermaid
flowchart LR
  P[Release owner signing process] -->|signed envelope| R[Release publication tool]
  R --> A[Local package copies, envelope JSON and detached signature]
  R -. publishing integration INCOMPLETE .-> DB[Supabase release records]
  DB --> Q[Python release discovery]
  Q --> V[Python signature and eligibility checks]
  Q --> N[Native release verifier]
  N -->|production trust absent| F[Reject; installation disabled]
  V -->|production trust absent| F
  V -->|authorized in configured build| D[Download and verify package]
```

### Windows supervisor and IPC

Python creates a pair of inherited anonymous pipes and restricts child handle inheritance using the
process startup handle list. It sends a random one-use secret before the native startup-ready byte.
The V2 request binds protocol version, installation identity, transaction ID, session ID, pipe
identifier, launcher PID, canonical roots and pending-sidecar identity under an HMAC. Native code
verifies the request, sidecar digest, process identity and release authorization before creating the
authenticated context. A keyed BLAKE2b derivation binds the session key to that context.

Frames use a four-byte little-endian length prefix and an 8192-byte maximum. V1 session messages use
compact sorted-key JSON and HMAC-SHA256 with exact sequence numbers. READY is server sequence 1;
client STATUS is sequence 1 in the independent client direction; server STATUS is sequence 2 because
READY already used server sequence 1. This is a single READY/STATUS exchange, not a persistent session:
there is no heartbeat, ongoing liveness monitoring, or COMPLETE/ERROR lifecycle exchange. Native pipe
I/O timeout/cancellation behavior still requires Windows validation and hardening. The HMAC proves
message authenticity under the handoff secret, not OS lock ownership.

```mermaid
sequenceDiagram
  participant P as Python launcher
  participant B as Python broker
  participant N as Native supervisor
  P->>B: start broker with restricted inherited handles
  B->>N: provision one-use secret on request pipe
  N-->>B: startup-ready byte
  B->>N: length-prefixed HMAC-authenticated V2 request
  N->>N: validate request, sidecar, process and release authorization
  N->>N: acquire/retain native installation lock
  N-->>B: authenticated READY, server sequence 1
  B->>N: authenticated STATUS, client sequence 1
  N->>N: validate with SessionValidator
  N-->>B: authenticated STATUS, server sequence 2
  N-->>B: installation remains disabled; supervisor exits after launcher lifecycle
```

```mermaid
flowchart TD
  L[Launcher process] -->|restricted inherited read/write ends| S[Native supervisor]
  S -->|LockFileEx byte 0| K[.aitutor-update.lock]
  L -->|one-use secret then V2 request| S
  S -->|startup byte, then READY/STATUS frames| L
  S --> A[Authorization checks]
  A --> D[Installer execution disabled]
  S -->|process exits / handle closes| K
```

The native supervisor currently owns the OS lock during `broker_mode()`. Python does not acquire
that lock, and there is no release/reacquire transfer. Python `msvcrt.locking` and native
`LockFileEx` both target byte zero in the authoritative `<app_path.parent>/.aitutor-update.lock`
file. The intended owner remains the supervisor process. This establishes exclusion while that
process lives, but does not by itself implement recovery or a completed installation transaction.

### Installation and recovery

The Python installer module has backup and recovery primitives, but the native broker does not yet
invoke a verified installer lifecycle. The launcher stub refuses pending installation and native
broker returns its installation-disabled result. Consequently process shutdown, backup restoration,
Inno Setup execution, restart, health verification, rollback and crash recovery are not an active
end-to-end update path.

```mermaid
flowchart TD
  A[Authenticated pending package] --> B[Supervisor process checks]
  B --> C[Installation lock held]
  C --> D[Installer authorization currently stops here]
  D --> X[No application mutation]
  D -. planned .-> E[Persist transaction and verified backup]
  E -. planned .-> F[Run per-user Inno Setup]
  F -. planned .-> G[Restart application]
  G -. planned .-> H[Version/build and backend health check]
  H -. success .-> I[Mark complete]
  H -. failure .-> J[Verified rollback and recovery state]
```

```mermaid
stateDiagram-v2
  [*] --> Prepared: planned transaction
  Prepared --> BackupCreated: planned verified backup
  BackupCreated --> Installing: planned authorized installer
  Installing --> Installed: planned installer success
  Installed --> HealthCheck: planned bounded check
  HealthCheck --> Complete: planned verified identity and service
  HealthCheck --> RollbackRequired: planned failure
  RollbackRequired --> RolledBack: planned allowlisted restoration verified
  Installing --> RecoveryRequired: planned crash/interruption
```

The state diagram above describes the intended state sequence supported by transaction primitives;
it is not evidence that the native installer lifecycle runs. Student data must remain outside any
application-file replacement allowlist and must not be removed by future backup/rollback operations.

### Security and data preservation

Release authenticity is fail-closed while production signing trust is unconfigured. Test trust is
isolated to native test builds. Package bytes are checked against signed size and SHA-256. Handoff
authentication binds the request to installation and process context, and one-use request/replay
guards exist. The native lock excludes competing updater operations while its owner process remains
alive. Current authenticated messaging is finite and one-shot; it does not provide heartbeat or
continuous session-loss protection. No authenticated message authorizes installation by itself.

The updater is intended to replace only allowlisted managed application files. User data that must
remain untouched includes:

| Student data | Preservation boundary |
|---|---|
| Profiles and settings | Per-user data/configuration, outside managed application payload |
| Chats and conversation history | User state store, not an installer target |
| Downloaded models | Per-user model/cache directories, not an application backup target |
| `config/online.json` and tokens | Per-user configuration; credentials must not be copied into release payloads |
| Logs | Per-user logs retained across application replacement |
| Browser profile | Per-user browser data outside the managed application tree |

These are safety requirements, not a claim that successful installation/rollback preservation has
been demonstrated end to end. Dedicated before/after update and rollback tests remain required.

```mermaid
flowchart LR
  subgraph Managed[Managed application tree]
    A[Launcher and backend files]
    M[Allowlisted update targets]
  end
  subgraph UserData[Per-user data; preserve]
    P[Profiles and settings]
    C[Chats and history]
    W[Downloaded models]
    O[config/online.json and tokens]
    G[Logs]
    B[Browser profile]
  end
  A --> M
  M -. update may replace only allowlisted files .-> A
  P -. outside mutation allowlist .-> UserData
  C -. preserved .-> UserData
  W -. preserved .-> UserData
  O -. preserved .-> UserData
  G -. preserved .-> UserData
  B -. preserved .-> UserData
```

```mermaid
flowchart TD
  A[Startup or manual request] --> B{Network available?}
  B -->|No| C[Continue offline; no package means no required-update block]
  B -->|Yes| D[Fetch release metadata]
  D --> E{Trust and eligibility pass?}
  E -->|No| F[Reject; log reason; keep tutor usable]
  E -->|Yes| G[Download and verify package]
  G -->|Failure| H[Keep current installation; retry policy is not implemented here]
  G -->|Success| I[Stage pending metadata]
  I --> J[Installation still disabled]
```

```mermaid
flowchart LR
  R[Release owner] -->|Ed25519 signed envelope| T[Configured trust store]
  T --> V{Known, non-revoked key and valid signature?}
  V -->|No / trust absent| X[Fail closed]
  V -->|Yes| E{Target and rollout eligible?}
  E -->|No| X
  E -->|Yes| H{Package size and SHA-256 match?}
  H -->|No| X
  H -->|Yes| P[Verified pending package]
  P --> S[Supervisor authorization required]
  S --> D[Install remains disabled]
```

### Remaining implementation status

| Capability | Status |
|---|---|
| Signed release discovery and eligibility code | IMPLEMENTED, subject to disabled production trust |
| Package download, signed size/hash checks, pending staging | IMPLEMENTED in Python |
| Startup/periodic schedule and retry policy | PLANNED or not verified in this implementation |
| Automatic Updates profile preference and manual UI | NOT VERIFIED in these files |
| Windows native request authorization and lock ownership | PARTIALLY IMPLEMENTED |
| READY + STATUS exchange | PARTIALLY IMPLEMENTED; one-shot only |
| Heartbeat and persistent liveness monitoring | NOT IMPLEMENTED |
| Inno Setup execution under supervisor | DISABLED |
| Restart and bounded backend health check | NOT IMPLEMENTED |
| Automated rollback after installer failure/crash | NOT INTEGRATED |
| macOS supervisor lifecycle | DEFERRED |
| Production signing trust | DISABLED until approved production trust is configured |
```
