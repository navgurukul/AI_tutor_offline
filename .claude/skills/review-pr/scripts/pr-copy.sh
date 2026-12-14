#!/usr/bin/env bash
# A copy of a pull request's head in a scratch folder, to read and test it without touching the
# main checkout (another session often works there).
# Usage: pr-copy.sh setup PR DIR             fetch the PR and dev, add a detached worktree at DIR
#        pr-copy.sh test DIR [changed|backend|frontend]   print PASS/FAIL per check
#        pr-copy.sh remove PR DIR            remove the worktree and the fetched ref
# GH_USER picks the gh account that can see the repo (default mayur-ng).
set -uo pipefail

what="${1:-}"
main="$(git worktree list --porcelain | sed -n '1s/^worktree //p')"
[[ -n "$main" ]] || { echo "Run this inside the repo."; exit 2; }

git_net() {  # git's stored login fails, so fetch with the gh account's token.
  GH_TOKEN="$(gh auth token -u "${GH_USER:-mayur-ng}")" \
    git -C "$main" -c credential.helper= -c 'credential.helper=!gh auth git-credential' "$@"
}

setup() {
  local pr="$1" dir="$2"
  [[ "$pr" =~ ^[0-9]+$ && -n "$dir" ]] || { sed -n '4,6p' "$0"; exit 2; }
  [[ -e "$dir" ]] && { echo "$dir already exists: remove it first, or pick another folder."; exit 2; }
  git_net fetch -q origin dev "+pull/$pr/head:refs/remotes/pr/$pr" || exit 1
  git -C "$main" worktree add -q --detach "$dir" "refs/remotes/pr/$pr" || exit 1
  # What git doesn't carry. Not backend/data: tests must not write the real databases.
  # The main checkout's packages when the copy's lock file matches the one installed there.
  # Otherwise (the PR or dev changed packages) a real install, or the missing packages would
  # fail the tests for that reason alone.
  if cmp -s "$dir/frontend/pnpm-lock.yaml" "$main/frontend/pnpm-lock.yaml"; then
    ln -s "$main/frontend/node_modules" "$dir/frontend/node_modules"
  else
    echo "Packages differ from the main checkout: installing them in the copy"
    (cd "$dir/frontend" && pnpm install --frozen-lockfile --prefer-offline >/dev/null) || echo "pnpm install failed: frontend checks may fail for that reason"
  fi
  # The models as a copy-on-write clone (instant, no extra disk on a Mac): with a link, three
  # path tests fail because the path resolves into the main checkout.
  if [[ ! -e "$dir/backend/models" ]] && ! cp -cR "$main/backend/models" "$dir/backend/models" 2>/dev/null; then
    rm -rf "$dir/backend/models"
    ln -s "$main/backend/models" "$dir/backend/models"
    echo "models linked, not cloned: 3 model-path tests will fail for that reason alone"
  fi
  echo "head $(git -C "$dir" rev-parse --short HEAD) · base origin/dev $(git -C "$main" rev-parse --short origin/dev)"
  echo "behind dev by $(git -C "$dir" rev-list --count HEAD..origin/dev) commits"
}

run() {  # name, folder, command...
  local name="$1" dir="$2"; shift 2
  local log; log="$(mktemp "${TMPDIR:-/tmp}/pr-check-$name.XXXXXX")"
  if (cd "$dir" && "$@") >"$log" 2>&1; then
    echo "PASS $name: $(grep -E '[0-9]+ passed|Tests  ' "$log" | tail -1 | sed 's/^[ =]*//; s/[ =]*$//')"
  else
    failed=1
    echo "FAIL $name (full log: $log)"
    tail -n 60 "$log" | cut -c1-300
  fi
}

test_copy() {
  local dir="$1" side="${2:-changed}"
  [[ -d "$dir" ]] || { echo "No copy at $dir"; exit 2; }
  failed=0
  local files; files="$(git -C "$dir" diff --name-only "$(git -C "$dir" merge-base HEAD origin/dev)" HEAD)"
  local backend=0 frontend=0
  case "$side" in
    backend) backend=1 ;;
    frontend) frontend=1 ;;
    changed)
      grep -qE '^(backend/|docs/architecture/openapi\.yaml|content/(curriculum|eval/practice)/)' <<<"$files" && backend=1
      grep -qE '^(frontend/|docs/architecture/openapi\.yaml)' <<<"$files" && frontend=1
      ;;
    *) sed -n '5p' "$0"; exit 2 ;;
  esac
  if [[ $backend == 1 ]]; then
    # The main venv with the copy's src first, so the PR's code is the one imported (the venv's
    # editable install points at the main checkout).
    run backend "$dir/backend" env PYTHONPATH=src "$main/backend/.venv/bin/python" -m pytest -q --tb=short --no-header
  fi
  if [[ $frontend == 1 ]]; then
    run lint "$dir/frontend" pnpm lint
    run typecheck "$dir/frontend" pnpm typecheck
    run vitest "$dir/frontend" pnpm test
  fi
  [[ $backend == 1 || $frontend == 1 ]] || echo "Nothing to run: no backend or frontend changes."
  exit $failed
}

remove() {
  local pr="$1" dir="$2"
  [[ "$pr" =~ ^[0-9]+$ && -n "$dir" ]] || { sed -n '6p' "$0"; exit 2; }
  if [[ -d "$dir" ]]; then
    # Only a worktree this script made: never the main checkout.
    local top; top="$(cd "$dir" && git rev-parse --show-toplevel 2>/dev/null)"
    [[ -n "$top" && "$top" != "$main" && "$(cd "$dir" && pwd -P)" == "$(cd "$top" && pwd -P)" ]] \
      || { echo "$dir is not a PR copy: not touching it."; exit 2; }
    [[ -L "$dir/frontend/node_modules" ]] && rm "$dir/frontend/node_modules"
    if [[ -L "$dir/backend/models" ]]; then rm "$dir/backend/models"; else rm -rf "$dir/backend/models"; fi
    git -C "$main" worktree remove "$dir" || { echo "Not removed: $dir has changes (git -C \"$dir\" status)."; exit 1; }
  fi
  git -C "$main" update-ref -d "refs/remotes/pr/$pr" 2>/dev/null
  git -C "$main" worktree prune
  echo "Removed the copy of #$pr."
}

case "$what" in
  setup) setup "${2:-}" "${3:-}" ;;
  test) test_copy "${2:-}" "${3:-changed}" ;;
  remove) remove "${2:-}" "${3:-}" ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac
