# Speech foundation implementation plan

**Status:** STT vertical slice implemented; real microphone verification pending · **Date:** 7 Oct 2026

## Repository and architecture

The current baseline is Mayur's `dev` application foundation. It already provides the FastAPI
`/api/v1` routes, session routes, SSE turn streaming, the speech WebSocket and REST endpoints, and a
React + Vite Tutor Conversation UI with text submission. This STT implementation connects behind
those existing boundaries:

- `frontend/` is the browser renderer and talks to the backend over local HTTP, SSE and the existing
  speech WebSocket.
- `backend/src/ai_tutor/api/` translates HTTP/WebSocket protocol messages to public component APIs.
- `speech/` owns STT/TTS ports and workflows; `speech/providers/sherpa/` owns Sherpa-specific code.
- `tutor/` owns a turn; `rag/` owns textbook retrieval; `llm/` owns local model ports/providers.
- `composition/` loads a profile and wires providers. `common/` is for small shared types/errors.
- `launcher/`, `packaging/` and `content/` provide process lifecycle, offline assets, and evaluation
  data. They remain separate from speech inference code.

## Proposed module structure

```text
backend/
  pyproject.toml
  profiles/dev.toml
  src/ai_tutor/
    api/{main.py,routes/v1/speech.py}
    composition/build.py
    speech/
      ports.py
      service.py
      providers/sherpa/{config.py,recognizer.py}
      tests/
frontend/
  package.json
  public/pcm16-worklet.js
  src/features/voice/micCapture.ts
  src/main.tsx
```

Later files should follow the existing architecture rather than introduce another pipeline:

- `tutor/turns.py` consumes a transcript and coordinates one answer.
- `rag/ports.py` and `rag/providers/{composed,sqlite_vec}/` retrieve local textbook passages.
- `llm/ports.py` and `llm/providers/ollama/` stream local chat tokens.
- `speech/providers/sherpa/` adds Piper synthesis behind `TextToSpeech`.
- `frontend/src/features/{tutor,voice}/` orchestrates answer SSE, sentence TTS requests and playback.

## Component responsibility map

| Component | Responsibility | Runs in |
|---|---|---|
| Microphone capture | Ask permission after a click; capture, downsample and packetize PCM16 | Browser renderer |
| API | Validate WebSocket origin, message order, format and size; relay transcript events | FastAPI process |
| Speech workflow | Own recognizer stream lifecycle and blocking worker pool | FastAPI process |
| Sherpa provider | Silero endpointing plus NeMo Canary-180M-Flash inference with live partials | FastAPI process |
| Tutor | Retrieval, prompt construction, local answer streaming, timing and persistence | FastAPI process |
| RAG | Local embedding/index search over shipped and student books | FastAPI process |
| Ollama provider | Local-only chat and embeddings over loopback HTTP | Ollama process |
| Piper provider | Local sentence synthesis to WAV | FastAPI process |
| Playback | Schedule returned WAV clips; stop/barging-in controls | Browser renderer |

The boundary is `ws://<same-origin>/api/v1/speech/stt/stream`: JSON start/stop messages,
20 ms binary mono PCM16LE frames at 16 kHz, and JSON ready/partial/final/error events. There is no
Electron IPC. The backend admits one active STT stream at a time. Later answer flow uses the
architecture's REST and SSE endpoints.

## Dependencies and offline behavior

Backend runtime: Python 3.12, FastAPI, Uvicorn, NumPy, `sherpa-onnx` and its native
`sherpa-onnx-core` runtime. Versions are pinned in `backend/pyproject.toml` and `backend/uv.lock`.
The browser runtime is React 19, Vite, TypeScript and built-in MediaDevices, AudioWorklet and
WebSocket APIs. No runtime package or component makes a cloud request. Model assets live under
`backend/models/stt/canary-180m-flash-int8/` (encoder, decoder, `tokens.txt`, VAD model and
generated manifest); the directory is ignored by Git and provisioned explicitly at setup. Startup
validates the pinned revision and asset hashes. The application never downloads model assets at
runtime. Run `uv run python -m ai_tutor.tools.check_environment` to report model/dependency readiness.

## Cross-platform rules

- The browser owns device discovery, mic permission and resampling, so device APIs do not depend on
  CoreAudio, WASAPI or a platform-specific Python capture library.
- The backend consumes only 16 kHz PCM. It resolves model files from an absolute app data path,
  never from the current working directory.
- Sherpa's native wheels and DLL/shared-library lookup must be checked on both Windows and macOS.
- The packaged browser must be launched at its configured loopback origin; packaged origins are
  explicitly allowed and all others are rejected before WebSocket accept.
- No native model binary, database or voice file is stored in the repository. The payload manifest
  must pin URLs/revisions and hashes before an installer ships.

## Incremental implementation and verification record

1. Backend speech protocol, lifecycle, Sherpa provider and browser capture are implemented behind
   Mayur's current API routes. The existing text composer displays an editable transcript.
2. Backend environment: Python 3.12.11, FastAPI 0.142.2, NumPy 2.2.6, Sherpa-ONNX/Core 1.13.8 and
   the pinned model all passed readiness validation. Backend tests: 16 passed.
3. Frontend checks: `pnpm test` passed (23 tests), `pnpm build` passed, and `pnpm lint` passed.
4. Synthetic OS-generated `en-IN` speech smoke: reference “The student asked about photosynthesis.”;
   hypothesis “THE STUDENT ASKED ABOUT PHOTOSYNTHES”; WER 0.20; first partial 42.3 ms; final result
   77.6 ms; decoder time 55 ms. This is one synthetic smoke case, not a student-speech or accent
   evaluation.
   The actual FastAPI WebSocket plus local Sherpa model emitted `ready`, `speech_started`, partials,
   and a final transcript for this prerecorded fixture. With 1 second of appended silence, the
   WebSocket also finalized with reason `silence` through the Silero VAD path.
5. Real browser microphone verification is pending because no controllable browser runtime is
   available here. Consent-based student evaluation recordings are also not yet present, so the
   candidate model is not production-validated.

The dev launch sequence after setup is:

```bash
cd backend
uv sync --group dev
uv run python -m ai_tutor.tools.fetch_stt_model  # explicit setup-time provisioning only
uv run python -m ai_tutor.tools.check_environment
uv run uvicorn ai_tutor.api.main:create_app --factory --reload
```

In a separate terminal, use `pnpm install --frozen-lockfile` and `pnpm dev` from `frontend/`. The UI
asks for microphone permission only after the student presses **Speak**. The transcript remains
editable in the existing composer and submits through the existing conversation flow.

## Decisions and deviations

- The backend uses NeMo Canary-180M-Flash through sherpa-onnx, with Silero VAD and live partial
  transcripts. Whisper is not included as a dependency or fallback.
- Canary uses Silero VAD and a 1.2 s trailing-silence threshold so ordinary pauses do not
  immediately finalize an utterance.
- Hindi/Hinglish remains an extension point via the speech port and profile. No second model is
  loaded in this slice.
- Canary model assets are pinned and SHA-256 verified at setup and startup. Piper voice licensing
  remains a later packaging gate; no model asset is downloaded at runtime.
