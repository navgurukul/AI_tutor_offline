---
name: feature
description: Build one feature from a GitHub issue number, or create the issue first from a description, with an approved plan, then test, review and open a pull request into dev.
argument-hint: "<issue number | description of a new feature> [complex]"
disable-model-invocation: true
model: sonnet
effort: medium
allowed-tools: Bash(gh issue view *) Bash(gh issue list *) Bash(gh pr list *) Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git branch --show-current) Bash(git ls-files *) Bash(git fetch origin dev) Bash(bash .claude/scripts/check.sh *) Bash(bash .claude/scripts/tutor-eval.sh *)
---

Request: $ARGUMENTS

You coordinate. The agents read and write the code in their own context. Don't read source files or full diffs yourself. Pass issue numbers, paths and short notes, never pasted code.

## 1. Issue
- **Starts with a number:** `gh issue view <n> --comments`. If it's closed, or an open pull request already covers it, stop and say so.
- **Otherwise, it's a new feature:** look for duplicates with `gh issue list --state all --search "<key words>"`. Show a likely match and ask which to use with AskUserQuestion. If there's none, fill in `${CLAUDE_SKILL_DIR}/issue-template.md` from what the user said and create the issue with `gh issue create --title ... --label enhancement --assignee @me --body-file ...`. Title it as the change, in plain words, not the area. Don't invent requirements. Give the user the new number.

You need testable acceptance criteria. If the issue has none, draft 2 to 5 and confirm them with the user in step 3, with the plan. If the goal itself is unclear, ask with AskUserQuestion before any agent starts.

If the issue holds several separate features, suggest splitting it and ask with AskUserQuestion which part to build first.

## 2. Branch
1. `git status --porcelain --untracked-files=no`. If it prints anything, stop: the user has uncommitted work. Ask what to do with AskUserQuestion. Never stash, reset or commit it yourself.
2. If the current branch is already `feature/<n>-...`, use it. Otherwise `git fetch origin dev`, then `git switch --no-track -c feature/<n>-<slug> origin/dev`.
3. Note any untracked files already there (`git ls-files --others --exclude-standard`). They are not part of this change.

## 3. Plan and approval
Start `feature-developer` in the foreground, in PLAN mode, with the issue number, branch and criteria. Pass `effort: "high"` if the user said `complex`, or the feature spans several components or changes the database. Never start at `xhigh`.

Show the user the plan and criteria as text. If the plan's **Size** is over about 500 lines, suggest splitting the issue first: the team keeps pull requests under about 500 changed lines, not counting lock files and generated files. Then ask with AskUserQuestion: "Build it" (Recommended), "Change the plan", "Stop". Nothing is built before approval.

## 4. Build
Resume the **same** agent with SendMessage in BUILD mode, with the approved plan's changes and criteria. It has already read the code.

- `plan changed`: show the user why and ask again.
- `stuck`: start a new `feature-developer` once with `effort: "xhigh"`, passing the plan and the first one's report. If that is stuck too, stop and report.

## 5. Test
Start `tester` with the criteria, changed files and the developer's RISK line. Add `TUTOR EVAL` only when the change can affect Ollama's answers or speed: `llm/`, `rag/`, prompt building or templates in `tutor/`, or `backend/profiles/`.

If it reports bugs, do a fix round (step 7) before the review, so the reviewer reads the code once.

## 6. Review
Start `diff-reviewer` with: slice name, `git diff HEAD -- <changed paths>`, the new files to read, the acceptance criteria as the spec, and a findings cap of 8. Pass `model: "opus"` for changes in `llm/`, `rag/`, `tutor/`, `guardrails/`, `composition/`, `api/routes/`, `common/registry.py` or `common/providers.py`. Over about 600 changed lines, split by path into 2 or 3 reviewers in parallel.

## 7. Fix rounds: 2 at most in total
Blocking: tester bugs, failed criteria, and `high` or `medium` review findings. Send them together to the **same** developer agent with SendMessage. Then resume the same tester or reviewer, asking only whether those points are fixed.

`low` findings don't start a round. List them in the pull request. If something still blocks after 2 rounds, stop without a pull request and tell the user what is left.

## 8. Pull request
1. Run `bash .claude/scripts/check.sh changed` yourself. It must pass.
2. `git add` the change's files by name, and commit with one plain sentence in the repo's style. No Claude attribution.
3. Push the branch and open the pull request with `gh pr create --base dev`. Body: `Closes #<n>` first, then what it adds and why, how each criterion was tested, eval numbers if run, open `low` findings, and what a person should check. If the issue has a **PR plan** with several steps, build only the next step that has no merged PR: that PR's body starts `Part of #<n> (step k of m)` instead, and only the last step's starts `Closes #<n>`.
4. Never merge.

## 9. Report
In under 150 words: the pull request link, what was built, tests and eval numbers if run, anything for a person to check, and which agents ran with which model and effort. If the change shows on screen, say that a screenshot must be added to the pull request by hand.
