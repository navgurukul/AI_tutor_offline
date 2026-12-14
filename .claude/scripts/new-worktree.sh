#!/usr/bin/env bash
# A second working copy for one issue, to work on two issues at once. Branches from origin/dev.
# (`claude --worktree` would name the branch worktree-NAME and skip the copies below.)
# Usage: new-worktree.sh fix|feature ISSUE SLUG     e.g. new-worktree.sh fix 123 mic-stops-early
# Remove it after merging: git worktree remove .claude/worktrees/issue-123
set -euo pipefail

kind="${1:-}" issue="${2:-}" slug="${3:-}"
if [[ ! "$kind" =~ ^(fix|feature)$ || ! "$issue" =~ ^[0-9]+$ || ! "$slug" =~ ^[a-z0-9-]+$ ]]; then
  sed -n '2,5p' "$0"; exit 2
fi
# The main checkout, also when run from another worktree.
main="$(git worktree list --porcelain | sed -n '1s/^worktree //p')"
tree="$main/.claude/worktrees/issue-$issue"
branch="$kind/$issue-$slug"

git -C "$main" fetch origin dev
if git -C "$main" show-ref --verify --quiet "refs/heads/$branch"; then
  git -C "$main" worktree add "$tree" "$branch"
else
  git -C "$main" worktree add --no-track -b "$branch" "$tree" origin/dev
fi

# Files git doesn't carry. On a Mac, cp -c makes instant copies that take no extra disk space.
clone() { [[ -e "$1" ]] || return 0; mkdir -p "$(dirname "$2")"; cp -cR "$1" "$2" 2>/dev/null || cp -R "$1" "$2"; }
for part in agents skills scripts; do
  mkdir -p "$tree/.claude/$part"
  cp -Rn "$main/.claude/$part/." "$tree/.claude/$part/" || true   # keeps the branch's own versions
done
[[ -e "$tree/CLAUDE.md" ]] || clone "$main/CLAUDE.md" "$tree/CLAUDE.md"   # until it is in git
[[ -e "$tree/backend/models" ]] || clone "$main/backend/models" "$tree/backend/models"
clone "$main/backend/data/user-library.db" "$tree/backend/data/user-library.db"
[[ -e "$tree/content/eval/results" ]] || clone "$main/content/eval/results" "$tree/content/eval/results"

(cd "$tree/backend" && uv sync -q --python 3.12 --all-extras --group dev)
(cd "$tree/frontend" && pnpm install --frozen-lockfile --silent)

command="bugfix"; [[ "$kind" == feature ]] && command="feature"
printf '\nReady. In a new terminal:\n  cd "%s" && claude\n  /%s %s\n' "$tree" "$command" "$issue"
