#!/usr/bin/env bash
# Waits until scripts/start.sh reports the UI up (exit 0) or a failure (exit 1), then prints
# the end of its log. Usage: wait_ready.sh [LOG] [TIMEOUT_SECONDS]
set -uo pipefail

log="${1:-backend/logs/start-app.log}"
timeout="${2:-240}"
ready='opens in its own window|AI Tutor is at'
failed='did not start|already in use|Run ./scripts/setup.sh first|is not on PATH|command not found|ERR_|Error:'

for _ in $(seq 1 "$timeout"); do
  if [[ -f "$log" ]]; then
    if grep -qE "$failed" "$log"; then
      echo "start.sh failed:"; tail -20 "$log"; exit 1
    fi
    if grep -qE "$ready" "$log"; then
      # Borderless mode prints "opens in its own window" before Vite is listening.
      for _ in $(seq 1 30); do
        curl -fsS --max-time 2 http://127.0.0.1:5173/ >/dev/null 2>&1 && break
        sleep 1
      done
      if curl -fsS --max-time 2 http://127.0.0.1:5173/ >/dev/null 2>&1; then
        echo "ready: UI http://127.0.0.1:5173/  API http://127.0.0.1:8000"; tail -6 "$log"; exit 0
      fi
      echo "start.sh reported ready, but nothing answers on :5173:"; tail -20 "$log"; exit 1
    fi
  fi
  sleep 1
done
echo "start.sh gave no ready or failure line in ${timeout}s:"; tail -20 "$log" 2>/dev/null; exit 1
