#!/usr/bin/env bash
# Latency and answer check with the local model: starts the eval backend (content/eval/README.md,
# step 1: Ollama only, its own database, port 8765), asks the 10 golden questions without the
# Claude judge, stops the backend and compares with the baseline run.
# Usage: bash .claude/scripts/tutor-eval.sh LABEL     e.g. issue-123
#        tutor-eval.sh baseline  on an up-to-date dev, once, and again when dev's answers change
set -uo pipefail

label="${1:?Usage: bash .claude/scripts/tutor-eval.sh LABEL (or: baseline)}"
root="$(git rev-parse --show-toplevel)" || exit 2
eval_dir="$root/content/eval"
data="$eval_dir/.data"
log="$data/eval-backend.log"
api="http://127.0.0.1:8765"

up() { curl -fsS --max-time 2 "$1" >/dev/null 2>&1; }
up http://127.0.0.1:11434/api/tags || { echo "NOT RUN: Ollama is not running."; exit 3; }
if lsof -tiTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "NOT RUN: port 8765 is in use, most likely by another eval."; exit 3
fi
[[ -f "$root/backend/data/user-library.db" ]] || { echo "NOT RUN: no textbook library in backend/data."; exit 3; }
[[ -x "$root/backend/.venv/bin/python" ]] || { echo "NOT RUN: run ./scripts/setup.sh first."; exit 3; }

mkdir -p "$data"
(cd "$eval_dir" && uv sync -q) || exit 2

cd "$root/backend" || exit 2
env -u AITUTOR_LLM_API_KEY AITUTOR_PROFILE=profiles/dev.toml \
  AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL=http://127.0.0.1:9 \
  AITUTOR_TUTOR_DB_PATH="$data/tutor-compare.db" \
  AITUTOR_LOG_DIR="$data/logs-compare" BIND_PORT=8765 \
  .venv/bin/python -m ai_tutor.api.serve >"$log" 2>&1 &
backend=$!
trap 'kill "$backend" 2>/dev/null; wait "$backend" 2>/dev/null' EXIT

for _ in $(seq 1 120); do
  up "$api/health" && break
  kill -0 "$backend" 2>/dev/null || break
  sleep 1
done
up "$api/health" || { echo "FAIL: the eval backend did not start. $log ends:"; tail -n 20 "$log" | cut -c1-300; exit 1; }

cd "$eval_dir" || exit 2
uv run python -m llm.compare_models --label "$label" --expect ollama --no-judge --quiet || exit 1
echo
if [[ "$label" == baseline ]]; then
  echo "Baseline saved."
elif ls results/compare_baseline_*.json >/dev/null 2>&1; then
  uv run python -m llm.compare_report --labels baseline "$label"
  echo "Answers: cd content/eval && uv run python -m llm.compare_report --labels baseline $label --answers --case <ID>"
else
  echo "No baseline to compare with. On dev, run: bash .claude/scripts/tutor-eval.sh baseline"
fi
