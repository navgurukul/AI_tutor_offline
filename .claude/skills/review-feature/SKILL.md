---
name: review-feature
description: Split pending changes into reviewable commits, then review each slice in a fresh-context diff-reviewer subagent against a short spec, using Sonnet for routine slices and Opus for core logic.
argument-hint: "[spec / acceptance criteria]"
disable-model-invocation: true
allowed-tools: Bash(git status *) Bash(git log *) Bash(git diff *) Bash(git show *) Bash(git ls-files *) Bash(git add *) Bash(git commit *)
---

## Current state
- Branch: !`git branch --show-current`
- Commits not on dev: !`git log --oneline origin/dev..HEAD`
- Uncommitted: !`git diff --shortstat HEAD`
- Status: !`git status --short`

Spec supplied: $ARGUMENTS

## Rules
- Plan from file names and line stats only. Don't read file contents or full diffs yourself; the reviewers do that in their own context.
- Never add Co-Authored-By or any other Claude attribution line to commit messages.

## 1. Spec
If a spec was supplied, use it. Otherwise draft 2–4 one-line acceptance criteria from the commit messages and `todo.txt`, labelled "inferred"; the user confirms it in step 2.

## 2. Slice
Skip this step if there are no uncommitted changes.

Group the uncommitted files (`git diff --stat HEAD` plus `git ls-files --others --exclude-standard`) into slices:
- Dependency order: shared types/ports → providers → domain logic → API wiring → frontend → docs.
- Each slice carries its own tests. Lock files and `.gitkeep` deletions go with the slice they belong to.
- Aim for at most ~500 changed lines per slice, lock files excluded. Each file goes in exactly one slice (no partial hunks).
- Mark each slice's risk:
  - **core**: LLM/RAG providers, tutor logic, composition/registry, request handling that does I/O. In this repo: `llm/`, `rag/`, `tutor/`, `guardrails/`, `composition/`, `api/routes/`, `common/registry.py`, `common/providers.py`.
  - **routine**: schemas, config/profiles, prompt templates, tests-only, frontend test config, docs.

Show the plan as a compact table (slice, files, ~lines, risk, commit message in the repo's short imperative style) followed by the spec. Then ask with AskUserQuestion, options: "Commit slices, then review" (Recommended), "Review working tree without committing", "Cancel". On commit, `git add` and `git commit` each slice in order.

## 3. Review
One `diff-reviewer` subagent per slice, all launched in a single message so they run in parallel, in the foreground.
- core: pass `model: "opus"`, findings cap 8. routine: default model (Sonnet), cap 5.
- Skip slices that are only lock files, docs or whitespace.
- If there was nothing uncommitted, slice `origin/dev..HEAD` by commit instead: one reviewer per commit, grouping tiny adjacent commits and splitting any commit over ~600 lines by path.

Each reviewer prompt contains only:
- slice name and risk
- the exact diff command: `git show <sha>` for a commit, or `git diff HEAD -- <paths>` plus the untracked paths to read for the working tree
- the spec
- the findings cap

Don't paste diffs or file contents into the prompt.

## 4. Report
Merge the reviewers' output: drop duplicates, sort by severity, keep `file:line`. Show:
- findings table: severity, file:line, defect, fix
- spec gaps
- one line per slice: model used, findings count

Then stop and offer to fix chosen findings. Don't edit code unprompted.
