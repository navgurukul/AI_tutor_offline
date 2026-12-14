#!/usr/bin/env bash
# Stops an AI Tutor started by scripts/start.sh. SIGTERM to the borderless launcher closes Chrome
# and Vite. start.sh then exits, and its trap stops (and waits for) the Ollama and backend it
# started. Without the borderless launcher (the plain `pnpm dev` path), start.sh itself gets the
# SIGTERM. Whatever still listens once start.sh has exited was not started by it.
set -uo pipefail

launcher=$(pgrep -f "^bash .*scripts/start\.sh")
if [[ -z "$launcher" ]]; then
  echo "No start.sh launcher is running; nothing stopped."
elif pid=$(pgrep -f "node scripts/dev-borderless.mjs"); then
  kill -TERM $pid
else
  kill -TERM $launcher
fi

# The backend takes a few seconds to shut down; start.sh exits once it has.
for _ in $(seq 1 30); do
  [[ -n "$launcher" ]] && kill -0 $launcher 2>/dev/null || break
  sleep 1
done
if [[ -n "$launcher" ]] && kill -0 $launcher 2>/dev/null; then
  echo "start.sh (pid $launcher) has not exited after 30 s; see backend/logs/start-app.log."
fi

left=$(lsof -iTCP -sTCP:LISTEN -P 2>/dev/null | grep -E ':(8000|5173|11434) ')
if [[ -z "$left" ]]; then
  echo "${launcher:+Stopped. }Ports 8000, 5173 and 11434 are free."
else
  echo "Still listening, not started by start.sh, so left alone:"
  echo "$left"
fi
