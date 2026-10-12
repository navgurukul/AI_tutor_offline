#!/usr/bin/env bash
# Starts AI Tutor on macOS or Linux: Ollama (if it isn't running), the backend, and the app.
# Run ./scripts/setup.sh once first. Ctrl+C stops everything this script started.
#
#   ./scripts/start.sh          the real tutor (Ollama and the textbook library)
#   ./scripts/start.sh --demo   real speech to text, but a dummy tutor answer and no Ollama
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backend="$root/backend"
frontend="$root/frontend"
api="http://127.0.0.1:8000"
mkdir -p "$backend/logs"
demo=0
[[ "${1:-}" == "--demo" ]] && demo=1

step() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }

[[ -d "$backend/.venv" && -d "$frontend/node_modules" ]] || fail "Run ./scripts/setup.sh first."

started=()
stop_all() {
  trap - EXIT INT TERM
  if ((${#started[@]})); then
    printf '\nStopping AI Tutor...\n'
    kill "${started[@]}" 2>/dev/null || true
    wait "${started[@]}" 2>/dev/null || true
  fi
}
trap stop_all EXIT INT TERM

up() { curl -fsS --max-time 2 "$1" >/dev/null 2>&1; }
wait_for() {  # url, seconds, name, log
  for _ in $(seq 1 "$2"); do up "$1" && return 0; sleep 1; done
  fail "$3 did not start in $2 s. See $4."
}

if [[ "$demo" -eq 1 ]]; then
  # Sherpa speech to text, a fake tutor and sample passages (scripts/demo-profile.toml).
  export AITUTOR_PROFILE="$root/scripts/demo-profile.toml"
  step "Demo mode: dummy tutor answers, Ollama not needed"
else
  step "Ollama"
  if up http://127.0.0.1:11434/api/tags; then
    echo "    already running"
  else
    ollama serve >"$backend/logs/ollama.log" 2>&1 &
    started+=($!)
    wait_for http://127.0.0.1:11434/api/tags 30 "Ollama" "backend/logs/ollama.log"
  fi
fi

step "Backend (http://127.0.0.1:8000)"
if up "$api/api/v1/sessions"; then
  # It keeps whichever profile it was started with: stop it first to switch real <-> demo.
  echo "    already running (with the profile it was started with)"
else
  (cd "$backend" && exec uv run uvicorn --app-dir src ai_tutor.api.main:create_app --factory \
    --host 127.0.0.1 --port 8000) >"$backend/logs/start-backend.log" 2>&1 &
  started+=($!)
  # The first start loads the speech and embedding models.
  wait_for "$api/api/v1/sessions" 120 "The backend" "backend/logs/start-backend.log"
fi

step "App"
# A dev server left running from an earlier `pnpm dev` holds the port, and Vite won't start.
if lsof -nP -iTCP:5173 -sTCP:LISTEN >/dev/null 2>&1; then
  fail "Port 5173 is already in use, most likely by an earlier 'pnpm dev'. Stop it, then re-run:
    kill \$(lsof -tiTCP:5173 -sTCP:LISTEN)"
fi
cd "$frontend"
if [[ "$(uname -s)" == "Darwin" ]]; then
  # A Chrome app window with no browser bars, as students will see it. Without Chrome,
  # the usual dev server and the default browser.
  if [[ -d "/Applications/Google Chrome.app" ]]; then
    pnpm dev:borderless
    exit 0
  fi
  pnpm dev &
  started+=($!)
  sleep 4 && open "http://127.0.0.1:5173/"
else
  pnpm dev &
  started+=($!)
  sleep 4 && (xdg-open "http://127.0.0.1:5173/" >/dev/null 2>&1 || true)
fi
echo "    AI Tutor is at http://127.0.0.1:5173/  (Ctrl+C to stop)"
wait
