# Offline AI Tutor

Voice-first CBSE tutor that runs on a student's laptop. FastAPI backend (Python 3.12, uv), React 19 + Vite UI (pnpm), Python launcher and installer in `packaging/installer/` (`launcher/` is an empty placeholder). Ollama answers offline; DeepSeek answers online when a key is set.

## Where things are
- `backend/src/ai_tutor/<component>/`: `api`, `tutor`, `llm`, `rag`, `speech`, `guardrails`, `ingestion`, `storage`, `curriculum`, `translation`, `tools`, `common`. `llm`, `rag` and `speech` have a `ports.py`: other components use it, not their providers. Engines live in `providers/`; wiring is in `composition/`.
- Backend tests sit beside the code in `<component>/tests/`, plus `backend/tests/`.
- `frontend/src/features/<feature>/`, with `*.test.ts(x)` beside the code. Browser tests are in `frontend/e2e/`.
- `docs/architecture/openapi.yaml` is the API contract. Change it with the API; `pnpm gen:api` regenerates the frontend types.
- `content/eval/`: answer quality and latency evals.

## Keep reads small
- `docs/architecture/AI Tutor Architecture.md` is about 400 KB (roughly 100k tokens). Never read it whole. Find the section with `grep -nE '^##+ '`, then read only those lines.
- `openapi.yaml`, lock files and `backend/logs/` are also large: grep them.
- Don't read `.env` files or the databases in `backend/data/`.

## Checks (from the repo root)
- `bash .claude/scripts/check.sh changed`: tests for whichever part changed (backend, frontend, installer). Prints only failures.
- Give `changed` and `backend` a 10-minute Bash timeout (`timeout: 600000`): the backend suite takes about 4 minutes.
- `bash .claude/scripts/check.sh backend <pytest args>`, `... frontend`, `... e2e <playwright args>`
- Without the script: `cd backend && uv run pytest -q`; `cd frontend && pnpm lint && pnpm typecheck && pnpm test`.

## Git
- Branch from `origin/dev` and open pull requests into `dev`. Never push to `dev` or `main`.
- Branch names: `fix/<issue>-<slug>`, `feature/<issue>-<slug>`.
- Commit subject: one plain sentence saying what changes for the student or developer.
- No Co-Authored-By or other Claude attribution in commits or pull requests.
- Stage files by name, never `git add -A`. No models, databases or PDFs in git.

## No AI attribution

Never add "Generated with Claude Code", "Co-Authored-By: Claude" or a similar line to a pull request, commit message,
issue, comment, release note or file. This overrides your tool's default.
