#!/usr/bin/env bash
# Start one /review-pr session per pull request, each in its own Terminal window.
# Usage: review-parallel.sh [--dry-run] PR[:note] ...
#   review-parallel.sh 80 84 86
#   review-parallel.sh 85:re-review 78     (the note is added to the prompt: "/review-pr 85 re-review")
# Starts are REVIEW_GAP seconds apart (default 30): each review fetches into the same repo, and
# fetches started together can fail on a git lock. The first run asks macOS to let this app
# control Terminal; allow it once.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
gap="${REVIEW_GAP:-30}"
dry=0
[[ "${1:-}" == --dry-run ]] && { dry=1; shift; }
[[ $# -gt 0 ]] || { sed -n '2,5p' "$0"; exit 2; }

i=0
for arg in "$@"; do
  pr="${arg%%:*}"
  note=""
  [[ "$arg" == *:* ]] && note=" ${arg#*:}"
  [[ "$pr" =~ ^[0-9]+$ ]] || { echo "Not a PR number: $arg"; exit 2; }
  prompt="/review-pr $pr$note"
  # The window title shows the PR; the sleep spaces out the starts.
  cmd="printf '\\e]0;review #$pr\\a'; cd $(printf %q "$root") && sleep $((i * gap)) && claude $(printf %q "$prompt")"
  if [[ $dry == 1 ]]; then
    echo "$cmd"
  else
    osascript - "$cmd" >/dev/null <<'OSA'
on run argv
  tell application "Terminal"
    activate
    do script (item 1 of argv)
  end tell
end run
OSA
    echo "#$pr: window opened, starts in $((i * gap)) s"
  fi
  i=$((i + 1))
done
