#!/usr/bin/env bash
# Starts the Slack watch in its own small Claude session (a Terminal window titled "Slack watch").
# It only checks Slack and sends new messages to the "Team Lead Agent" session, which handles them.
# Running it again closes the old watch session first, so a fresh start each morning keeps it small.
# Timetable (Mon-Sat; off on Sunday): every 10 min 10:00-17:00, every 30 min 08:00-10:00 and 17:00-21:00.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
marker="SLACK-WATCH-SESSION"
pkill -f "$marker" 2>/dev/null && echo "Closed the old Slack watch session." || true
prompt="$marker. You are only the Slack watch: you check Slack and tell the Team Lead Agent session; you never review, react, reply or post. Create these recurring cron jobs with CronCreate, each with prompt /lead-slack-watch:
'4-54/10 10-16 * * 1-6' (every 10 min, 10:04-16:54), '3,33 8-9,17-20 * * 1-6' (every 30 min, 08:03-09:33 and 17:03-20:33), '3 21 * * 1-6' (21:03, the last check).
Then run /lead-slack-watch once now. Keep every reply to one line."
cmd="printf '\\e]0;Slack watch\\a'; cd $(printf %q "$root") && claude $(printf %q "$prompt")"
osascript - "$cmd" >/dev/null <<'OSA'
on run argv
  tell application "Terminal"
    do script (item 1 of argv)
  end tell
end run
OSA
echo "Slack watch window opened."
