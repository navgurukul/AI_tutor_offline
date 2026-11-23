# Existing System Analysis: Offline AI Tutor & Evaluation Architecture

## 1. Repository Overview

- **Project Name:** AI Tutor Offline (`navgurukul/AI_tutor_offline`)
- **Repository Location:** `/Users/varsharajput/Desktop/AI-Labs/AI_tutor_offline`
- **Current Branch:** `llm-evaluation`
- **Environment & Tooling:**
  - Python 3.12 (managed via `uv`) in `backend/`
  - Frontend: React + TypeScript (Vite + pnpm) in `frontend/`
  - Models stored locally in `backend/models/` (RAG E5 embeddings, Sherpa STT Canary, Piper TTS SPICOR)
  - Local database storage: `backend/data/` (SQLite for state and conversations, `sqlite-vec` for vectorized textbook retrieval)

---

## 2. Existing Architecture

```
                       ┌─────────────────────────────────────────────────────────────┐
                       │                     React Frontend App                      │
                       │               (Browser / Chrome App Borderless)             │
                       └──────────────────────────────┬──────────────────────────────┘
                                                      │ HTTP / SSE / WS
                                                      ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                             FastAPI Backend Service                                              │
│                                                 (Port 8000)                                                      │
├────────────────────────────────┬────────────────────────────────────────┬────────────────────────────────────────┤
│        Profiles & Turns        │               RAG Port                 │            Speech Ports                │
│    `/api/v2/profiles/...`      │       `/api/v1/rag/retrieve`           │       `/api/v1/speech/...`             │
└───────────────┬────────────────┴────────────────────┬───────────────────┴────────────────────┬───────────────────┘
                │                                     │                                        │
                ▼                                     ▼                                        ▼
┌───────────────────────────────┐ ┌───────────────────────────────────────┐ ┌──────────────────────────────────────┐
│        LLM Orchestrator       │ │          Knowledge Base               │ │          Speech Pipeline             │
│   (Hybrid / Ollama Qwen)      │ │   (sqlite-vec + intfloat/e5-small)    │ │ (Canary-180M STT / Piper SPICOR TTS) │
│ • Primary: DeepSeek / Gateway │ │ • Database: backend/data/user-library │ └──────────────────────────────────────┘
│ • Fallback: Ollama local      │ │ • Book: Class 12 Physics (236 pages)  │
│   model (qwen3.5:2b / Qwen)   │ └───────────────────────────────────────┘
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│          Ollama Local         │
│   (http://127.0.0.1:11434)    │
│   • Generation: Qwen          │
│   • Judge: gemma4:12b (eval)  │
└───────────────────────────────┘
```

---

## 3. API Request & Response Format

### A. Endpoint Specifications
- **Base URL:** `http://127.0.0.1:8000`
- **New Turn (First Question / New Chat):** `POST /api/v2/profiles/{profile_id}/turns`
- **Follow-up Turn (Existing Chat):** `POST /api/v2/profiles/{profile_id}/sessions/{session_id}/turns`
- **RAG Passage Retrieval Endpoint:** `POST /api/v1/rag/retrieve`

### B. Request Formats

#### 1. Turn Generation Request (`POST /api/v2/profiles/{profile_id}/turns`)
- **Headers:**
  - `Content-Type: application/json`
  - `Accept: application/json` (for synchronous JSON completion) or `Accept: text/event-stream` (for SSE streaming)
- **Payload:**
```json
{
  "question": "What is Coulomb's Law?",
  "input_mode": "text",
  "subject": "physics"
}
```

#### 2. Standalone RAG Retrieval Request (`POST /api/v1/rag/retrieve`)
- **Payload:**
```json
{
  "query": "What is Coulomb's Law?",
  "grade": 12,
  "subject": "physics",
  "k": 5,
  "max_distance": 0.17
}
```

### C. Response Formats

#### 1. Synchronous JSON Turn Response (`Accept: application/json`)
```json
{
  "turn_id": "01a1394fdb9f734ca3d4f3aaabaccad0",
  "session_id": "01a18cc17ad1707bba6941dc64d80419",
  "profile_id": "01a1394fdb9f734ca3d4f3aaabaccad0",
  "seq": 1,
  "question": "What is Coulomb's Law?",
  "input_mode": "text",
  "subject": "physics",
  "class_level": 12,
  "status": "completed",
  "answer": "Coulomb's Law states that the electrostatic force between two stationary point charges...",
  "finish_reason": "stop",
  "error_code": null,
  "sources": [
    {
      "book_id": "s-f2913d477b15",
      "title": "string",
      "grade": 12,
      "subject": "physics",
      "chapter": "ELECTRIC CHARGES AND FIELDS",
      "heading": "Coulomb's Law",
      "page_start": 10,
      "page_end": 14,
      "library": "student",
      "distance": 0.1142
    }
  ],
  "model": "ollama:qwen3.5:2b-q4_K_M",
  "usage": {
    "prompt_tokens": 512,
    "completion_tokens": 124
  },
  "timings": {
    "retrieval_ms": 78,
    "prefill_ms": 280,
    "ttft_ms": 395,
    "total_ms": 2150
  },
  "created_at": "2026-11-18T06:30:00.000000Z",
  "completed_at": "2026-11-18T06:30:02.150000Z"
}
```

#### 2. Streaming Response (`Accept: text/event-stream`)
- Emits events in order:
  1. `turn.started`: Metadata, `turn_id`, `session_id`, `new_session: true`, `model`.
  2. `retrieval.completed`: `sources`, `context_chars`, `retrieval_ms`.
  3. `answer.delta`: Chunks of text tokens (`{"text": "..."}`).
  4. `answer.completed`: Full final answer, token usage, and latency timings (`ttft_ms`, `total_ms`).

---

## 4. Existing User Profile / User ID Handling

- In AI Tutor, user identities are represented as **Profiles** stored in `backend/data/tutor.db`.
- Each profile has a unique hex string `profile_id` (e.g., `01a1394fdb9f734ca3d4f3aaabaccad0`) and an assigned `class_level` (Grade 6 to 12).
- Class 12 profiles currently available in `tutor.db`:
  - `01a1394fdb9f734ca3d4f3aaabaccad0` (Name: "Brave Panda", Class: 12)
  - `01a143950a3f7768819d8e01aec82d41` (Name: "Mighty Lion", Class: 12)
  - `01a18cc17ad1707bba6941dc64d80419` (Name: "Cheerful Lion", Class: 12)
- When a student asks a question, the student's `class_level` (12) filters the textbook database query so only Class 12 materials (such as Class 12 Physics) are retrieved.

---

## 5. Generation Model Details

- **Model Family:** Qwen (`qwen3.5:2b-q4_K_M` in local Ollama; referenced in project specs as Qwen generation model).
- **Inference Server:** Local Ollama (`http://127.0.0.1:11434`).
- **Configuration File:** `backend/profiles/dev.toml` and `backend/profiles/reference-8gb.toml`.
- **Generation Parameters:**
  - `temperature = 0.3`
  - `max_tokens = 1600`
  - `num_ctx = 4096`
- **Token Instrumentation:** The API measures and returns exact `usage` (`prompt_tokens`, `completion_tokens`) and `timings` (`retrieval_ms`, `prefill_ms`, `ttft_ms`, `total_ms`).

---

## 6. RAG Pipeline Details

- **Vector Database:** `sqlite-vec` extension on SQLite (`backend/data/user-library.db`).
- **Embedding Model:** `intfloat/e5-small-v2` ONNX format running offline via ONNX Runtime (`backend/models/rag/model.onnx`).
- **Indexed Textbook Content:**
  - Textbook: `NCERT-Class-12-Physics-Part-1.pdf` (Book ID: `s-f2913d477b15`, 236 pages, 576 text chunks).
  - Chapters:
    1. Electric Charges and Fields
    2. Electrostatic Potential and Capacitance
    3. Current Electricity
    4. Moving Charges and Magnetism
    5. Magnetism and Matter
    6. Electromagnetic Induction
    7. Alternating Current
    8. Electromagnetic Waves
- **Chunk Retrieval:** Top-$k$ similarity search (default $k=5$, cosine distance cutoff $\le 0.17$).
- **Context Passages:** Stored in `chunks` table in `user-library.db` with full text, heading, chapter, and page boundaries.

---

## 7. DeepEval & Judge Model Setup

- **Judge Model:** `gemma4:12b` via Ollama.
- **DeepEval:** Version `4.3.4` installed in `backend/.venv`.
- **Ollama Client:** Version `0.40.11` running locally.
- **Model Registry Check:** Manifest confirmed on registry (`gemma4:12b`, ~7.38 GB). Needs to be pulled into local Ollama via `ollama pull gemma4:12b`.

---

## 8. Missing Information & Confirmations Needed From User

1. **User ID Selection:** Confirmation of which existing Class 12 profile ID should be used (e.g. `01a1394fdb9f734ca3d4f3aaabaccad0` - "Brave Panda", Class 12).
2. **Textbook PDF Confirmation:** Confirming `NCERT-Class-12-Physics-Part-1.pdf` located in the root repository directory is the designated textbook for dataset extraction.
3. **Judge Model Pull Approval:** Approval to execute `ollama pull gemma4:12b` (download size ~7.4 GB).
