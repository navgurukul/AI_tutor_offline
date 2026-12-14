#!/usr/bin/env bash
# Runs the repo's checks and prints one line per pass, or the end of the log on a failure, so an
# agent doesn't read thousands of lines of passing output.
# Usage: check.sh changed | backend [pytest args] | frontend | e2e [playwright args]
#   changed: backend, frontend and/or installer, whichever differs from origin/dev (commits, edits, new files)
#   pytest paths are relative to backend/ (a leading backend/ or frontend/ is removed)
set -uo pipefail

root="$(git rev-parse --show-toplevel)" || exit 2
logs="$(mktemp -d "${TMPDIR:-/tmp}/tutor-check.XXXXXX")"
failed=0

run() {  # name, folder, command...
  local name="$1" dir="$2"; shift 2
  local log="$logs/$name.log"
  if (cd "$root/$dir" && "$@") >"$log" 2>&1; then
    echo "PASS $name: $(grep -E '[0-9]+ passed|Tests  ' "$log" | tail -1 | sed 's/^[ =]*//; s/[ =]*$//')"
  else
    failed=1
    echo "FAIL $name (full log: $log)"
    tail -n 60 "$log" | cut -c1-300
  fi
}

backend() { run backend backend uv run pytest -q --tb=short --no-header "$@"; }
frontend() {
  run lint frontend pnpm lint
  run typecheck frontend pnpm typecheck
  run vitest frontend pnpm test
}
e2e() {
  for port in 8010 5180; do
    if lsof -tiTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
      echo "NOT RUN e2e: port $port is in use, most likely by a browser test in another session."
      exit 3
    fi
  done
  run e2e frontend pnpm e2e "$@"
}

what="${1:-changed}"
[[ $# -gt 0 ]] && shift
args=()
for arg in "$@"; do
  case "$what" in
    backend) arg="${arg#backend/}" ;;
    e2e) arg="${arg#frontend/}" ;;
  esac
  args+=("$arg")
done

case "$what" in
  backend) backend ${args[@]+"${args[@]}"} ;;
  frontend) frontend ;;
  e2e) e2e ${args[@]+"${args[@]}"} ;;
  changed)
    base="$(git -C "$root" merge-base HEAD origin/dev)" || { echo "No origin/dev: run git fetch origin dev"; exit 2; }
    files="$(git -C "$root" diff --name-only "$base"; git -C "$root" ls-files --others --exclude-standard "$root")"
    ran=0
    # The API contract and the practice cases are read by backend tests; the contract also makes the UI's types.
    if grep -qE '^(backend/|docs/architecture/openapi\.yaml|content/(curriculum|eval/practice)/)' <<<"$files"; then backend; ran=1; fi
    if grep -qE '^(frontend/|docs/architecture/openapi\.yaml)' <<<"$files"; then frontend; ran=1; fi
    # The launcher and installer: the same command CI runs.
    if grep -qE '^packaging/installer/' <<<"$files"; then
      run installer . uv run --project backend --frozen pytest packaging/installer/tests -q --tb=short --no-header; ran=1
    fi
    [[ $ran == 1 ]] || echo "Nothing to run: no backend, frontend or installer changes against origin/dev."
    ;;
  *) sed -n '2,6p' "$0"; exit 2 ;;
esac
exit $failed
