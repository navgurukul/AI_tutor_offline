#!/usr/bin/env bash
# Starts MITRA on macOS, Windows or Linux: Ollama (if it isn't running), the backend, and the
# app. Run ./scripts/setup.sh once first. Ctrl+C stops everything this script started.
# On Windows, run it in Git Bash (installed with Git for Windows, https://git-scm.com).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backend="$root/backend"
frontend="$root/frontend"
api="http://127.0.0.1:8000"
app="http://127.0.0.1:5173/"
mkdir -p "$backend/logs"

# This machine's own settings, such as the online model's gateway and token, the way the Windows
# launcher passes them from online.json. Git ignores .env; .env.example lists what it may hold.
if [[ -f "$root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$root/.env"
  set +a
fi

step() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }

os="$(uname -s)"
case "$os" in
  MINGW* | MSYS* | CYGWIN*)
    os=Windows
    # Where setup's installers put uv, Node.js and Ollama, for a window opened before them.
    local_app_data="$(cygpath -u "${LOCALAPPDATA:-$HOME/AppData/Local}")"
    export PATH="$HOME/.local/bin:/c/Program Files/nodejs:$local_app_data/Programs/Ollama:$PATH"
    ;;
esac

[[ -d "$backend/.venv" && -d "$frontend/node_modules" ]] || fail "Run ./scripts/setup.sh first."

started=()
stop_all() {
  trap - EXIT INT TERM
  if ((${#started[@]})); then
    printf '\nStopping MITRA...\n'
    for pid in "${started[@]}"; do
      if [[ "$os" == "Windows" ]]; then
        # Git Bash's kill doesn't reach the Windows programs a process started (Python under
        # uv, Node under pnpm), so the whole tree is stopped by its Windows process id.
        winpid="$(cat "/proc/$pid/winpid" 2>/dev/null || true)"
        [[ -n "$winpid" ]] && taskkill //F //T //PID "$winpid" >/dev/null 2>&1 || true
      fi
      kill "$pid" 2>/dev/null || true
    done
    wait "${started[@]}" 2>/dev/null || true
  fi
  # The installed MITRA app outlives the dev server; close it too, as the borderless window is.
  if [[ -n "${mitra_app_ref:-}" ]]; then
    osascript -e "if $mitra_app_ref is running then tell $mitra_app_ref to quit" >/dev/null 2>&1 || true
  fi
}
trap stop_all EXIT INT TERM

up() { curl -fsS --max-time 2 "$1" >/dev/null 2>&1; }
wait_for() {  # url, seconds, name, log
  for _ in $(seq 1 "$2"); do up "$1" && return 0; sleep 1; done
  fail "$3 did not start in $2 s. See $4."
}

# Which process listens on the app's port, if any. Empty when it is free: lsof then fails, which
# must not stop the script (set -e).
port_owner() {
  if [[ "$os" == "Windows" ]]; then
    netstat -ano | tr -d '\r' | awk '$2 ~ /:5173$/ && $4 == "LISTENING" {print $5; exit}' || true
  else
    lsof -tiTCP:5173 -sTCP:LISTEN 2>/dev/null | head -1 || true
  fi
}

# Chrome, for the app window with no browser bars; empty when it isn't installed.
find_chrome() {
  if [[ "$os" == "Darwin" ]]; then
    [[ -d "/Applications/Google Chrome.app" ]] && echo "/Applications/Google Chrome.app"
  elif [[ "$os" == "Windows" ]]; then
    for path in "${CHROME_BIN:-}" \
      "/c/Program Files/Google/Chrome/Application/chrome.exe" \
      "/c/Program Files (x86)/Google/Chrome/Application/chrome.exe" \
      "$local_app_data/Google/Chrome/Application/chrome.exe"; do
      [[ -n "$path" && -f "$path" ]] && { echo "$path"; return; }
    done
  fi
  return 0
}

open_url() {
  case "$os" in
    Darwin) open "$1" ;;
    Windows) cmd.exe //c start "" "$1" ;;
    *) xdg-open "$1" >/dev/null 2>&1 || true ;;
  esac
}

step "Ollama"
if up http://127.0.0.1:11434/api/tags; then
  echo "    already running"
else
  ollama serve >"$backend/logs/ollama.log" 2>&1 &
  started+=($!)
  wait_for http://127.0.0.1:11434/api/tags 30 "Ollama" "backend/logs/ollama.log"
fi

step "Backend ($api)"
if up "$api/api/v2/profiles"; then
  echo "    already running"
else
  (cd "$backend" && exec uv run uvicorn --app-dir src ai_tutor.api.main:create_app --factory \
    --host 127.0.0.1 --port 8000) >"$backend/logs/start-backend.log" 2>&1 &
  started+=($!)
  # The first start loads the speech and embedding models.
  wait_for "$api/api/v2/profiles" 120 "The backend" "backend/logs/start-backend.log"
fi

step "App"
# A dev server left running from an earlier `pnpm dev` holds the port, and Vite won't start.
owner="$(port_owner)"
if [[ -n "$owner" ]]; then
  if [[ "$os" == "Windows" ]]; then
    fail "Port 5173 is already in use, most likely by an earlier 'pnpm dev'. Stop it, then re-run:
    taskkill //F //PID $owner"
  fi
  fail "Port 5173 is already in use, most likely by an earlier 'pnpm dev'. Stop it, then re-run:
    kill $owner"
fi
cd "$frontend"
# MITRA installed from Chrome ("Install MITRA") runs as its own Mac app, with its icon in the Dock.
# Chrome names the app after the manifest's name, and the student may rename it while installing,
# so it is found by the address it opens, or else by a name that starts with MITRA.
plist_value() { /usr/libexec/PlistBuddy -c "Print :$2" "$1/Contents/Info.plist" 2>/dev/null || true; }
find_mitra_app() {
  local dir="$HOME/Applications/Chrome Apps.localized" candidate
  for candidate in "$dir"/*.app; do
    [[ "$(plist_value "$candidate" CrAppModeShortcutURL)" == "$app"* ]] && { echo "$candidate"; return; }
  done
  for candidate in "$dir"/MITRA*.app; do
    [[ -d "$candidate" ]] && { echo "$candidate"; return; }
  done
  return 0
}
mitra_app=""
[[ "$os" == "Darwin" ]] && mitra_app="$(find_mitra_app)"
if [[ -n "$mitra_app" ]]; then
  pnpm dev &
  dev_pid=$!
  started+=("$dev_pid")
  wait_for "$app" 30 "The app" "this window"
  # Quit it on exit by its bundle id, or else by its name, even if open launches it and then fails.
  mitra_app_id="$(plist_value "$mitra_app" CFBundleIdentifier)"
  mitra_app_ref="application \"$(basename "$mitra_app" .app)\""
  [[ -n "$mitra_app_id" ]] && mitra_app_ref="application id \"$mitra_app_id\""
  if open -a "$mitra_app"; then
    echo "    MITRA opens as its own app  (Ctrl+C here to stop)"
    wait "$dev_pid"
    exit 0
  fi
  # The app didn't open: free the port again and use the borderless window below. Vite runs under
  # pnpm, so whatever still holds the port is stopped too.
  echo "    $(basename "$mitra_app") didn't open; using the borderless window instead"
  kill "$dev_pid" 2>/dev/null || true
  wait "$dev_pid" 2>/dev/null || true
  still_started=()
  for pid in "${started[@]}"; do [[ "$pid" == "$dev_pid" ]] || still_started+=("$pid"); done
  started=(${still_started[@]+"${still_started[@]}"})
  for _ in $(seq 1 10); do
    owner="$(port_owner)"
    [[ -z "$owner" ]] && break
    kill "$owner" 2>/dev/null || true
    sleep 1
  done
  owner="$(port_owner)"
  [[ -z "$owner" ]] || fail "Port 5173 is still held by the dev server MITRA started. Stop it, then re-run:
    kill $owner"
fi
if [[ "$os" != "Linux" && -n "$(find_chrome)" ]]; then
  # A Chrome app window with no browser bars, as students will see it.
  echo "    MITRA opens in its own window  (Ctrl+C here to stop)"
  pnpm dev:borderless
  exit 0
fi
# Without Chrome: the usual dev server, opened in the default browser.
pnpm dev &
started+=($!)
wait_for "$app" 30 "The app" "this window"
open_url "$app"
echo "    MITRA is at $app  (Ctrl+C to stop)"
wait
