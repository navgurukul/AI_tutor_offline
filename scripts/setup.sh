#!/usr/bin/env bash
# One-time setup for AI Tutor on macOS or Linux, then starts the app.
#
#   ./scripts/setup.sh              set everything up, then start the app
#   ./scripts/setup.sh --no-start   set everything up only
#
# Installs what is missing (uv, Node.js and pnpm, Ollama), then the backend and frontend
# packages, downloads the speech models (Sherpa speech to text and its capitalisation model,
# the Piper voice; each checked against its pinned hash) and the tutor's Ollama model, and checks that the E5 embedding weights are in place (they are shared
# separately; see the README). Safe to re-run: every step that is already done is skipped.
# Needs the internet once; after that the app runs offline. macOS and Linux only.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backend="$root/backend"
frontend="$root/frontend"
start_after=1
[[ "${1:-}" == "--no-start" ]] && start_after=0

step() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }
note() { printf '    %s\n' "$*"; }
fail() { printf '\n\033[1;31mSetup stopped: %s\033[0m\n' "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }

os="$(uname -s)"
case "$os" in
  Darwin | Linux) ;;
  *) fail "this script is for macOS and Linux." ;;
esac

# 1. uv: installs Python 3.12 and the backend's packages.
step "Checking uv (Python and backend packages)"
if ! has uv; then
  note "Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  has uv || fail "uv did not install. See https://docs.astral.sh/uv/getting-started/installation/"
fi
note "$(uv --version)"

# 2. Node.js 20+ and pnpm: the frontend.
step "Checking Node.js and pnpm (frontend)"
node_major() { node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0; }
if ! has node || [[ "$(node_major)" -lt 20 ]]; then
  if [[ "$os" == "Darwin" ]] && has brew; then
    note "Installing Node.js 20 with Homebrew..."
    brew install node@20
    export PATH="$(brew --prefix node@20)/bin:$PATH"
  else
    fail "Node.js 20 or newer is needed. Install it from https://nodejs.org (LTS), then re-run."
  fi
fi
if ! has pnpm; then
  note "Installing pnpm..."
  corepack enable pnpm 2>/dev/null || npm install --global pnpm@9
fi
note "node $(node --version), pnpm $(pnpm --version)"

# 3. Ollama: runs the tutor's language model on this laptop.
step "Checking Ollama (the tutor's language model)"
if ! has ollama; then
  if [[ "$os" == "Darwin" ]]; then
    has brew || fail "Install Ollama from https://ollama.com/download, then re-run."
    note "Installing Ollama with Homebrew..."
    brew install ollama
  else
    note "Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
  fi
fi
note "$(ollama --version 2>/dev/null | tail -1)"

# 4. Backend packages, into backend/.venv with Python 3.12.
step "Installing backend packages (Python 3.12)"
( cd "$backend" && uv sync --python 3.12 --all-extras --group dev )

# 5. Models. Each speech model is checked against its pinned size and hash.
step "Downloading the speech-to-text model (about 70 MB, once)"
( cd "$backend" && uv run python -m ai_tutor.tools.fetch_stt_model )
step "Downloading the transcript capitalisation model (once)"
( cd "$backend" && uv run python -m ai_tutor.tools.fetch_stt_case_model )
step "Downloading the Piper Indian English voice (once)"
( cd "$backend" && uv run python -m ai_tutor.tools.fetch_tts_model )
step "Checking the E5 embedding weights"
e5="$backend/src/ai_tutor/rag/models/embeddings/e5-small/model.safetensors"
if [[ -f "$e5" ]]; then
  note "model.safetensors is in place."
else
  fail "the E5 weights are missing. Copy model.safetensors (about 470 MB, shared separately;
    see the README) to $e5, then re-run."
fi

# 6. Ollama's server and the model the development profile asks for.
step "Starting Ollama and pulling the tutor's model"
ollama_up() { curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; }
if ! ollama_up; then
  mkdir -p "$backend/logs"
  note "Starting 'ollama serve' in the background (log: backend/logs/ollama.log)..."
  nohup ollama serve >"$backend/logs/ollama.log" 2>&1 &
  for _ in $(seq 1 30); do ollama_up && break; sleep 1; done
  ollama_up || fail "Ollama did not start. See backend/logs/ollama.log."
fi
model="$(cd "$backend" && uv run python -c \
  'import tomllib; print(tomllib.load(open("profiles/dev.toml", "rb"))["chat_model"]["model"])')"
if ollama list | awk 'NR > 1 {print $1}' | grep -qx "$model"; then
  note "$model is already pulled."
else
  note "Pulling $model (about 2 GB, once)..."
  ollama pull "$model"
fi

# 7. Frontend packages.
step "Installing frontend packages"
( cd "$frontend" && pnpm install )

# 8. Textbooks: answers only come from the books once some are in the library.
step "Checking the textbook library"
books="$(cd "$backend" && uv run python -c '
import sqlite3, pathlib
db = pathlib.Path("data/user-library.db")
print(sqlite3.connect(db).execute("SELECT COUNT(*) FROM books").fetchone()[0] if db.exists() else 0)
' 2>/dev/null || echo 0)"
if [[ "$books" -gt 0 ]]; then
  note "The library already holds $books books."
else
  note "No textbooks yet. Answers won't come from the books until some are added:"
  note "  upload PDFs through http://127.0.0.1:8000/docs (POST /api/v1/library/books)."
fi

# Sample chats for the default profile (Bright Dolphin): the history the API serves until the
# tutor saves its own answers. Fixed ids, so re-running adds nothing.
step "Adding the sample chat history"
( cd "$backend" && uv run python -m ai_tutor.tools.seed_history )

# 9. Everything in place?
step "Checking the environment"
( cd "$backend" && uv run python -m ai_tutor.tools.check_environment )

printf '\n\033[1;32mSetup is done.\033[0m From now on, start the app with ./scripts/start.sh\n'
if [[ "$start_after" -eq 1 ]]; then
  exec "$root/scripts/start.sh"
fi
