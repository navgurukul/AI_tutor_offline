---
name: bugfix
description: Fix one bug from a GitHub issue number, or create the issue first from a description, then test, review and open a pull request into dev.
argument-hint: "<issue number | description of a new bug> [risky]"
disable-model-invocation: true
model: sonnet
effort: medium
allowed-tools: Bash(gh issue view *) Bash(gh issue list *) Bash(gh pr list *) Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git branch --show-current) Bash(git ls-files *) Bash(git fetch origin dev) Bash(bash .claude/scripts/check.sh *) Bash(bash .claude/scripts/tutor-eval.sh *)
---

Request: $ARGUMENTS

You coordinate. The agents read and write the code in their own context. Don't read source files or full diffs yourself. Pass issue numbers, paths and short notes, never pasted code.

## 1. Issue
- **Starts with a number:** `gh issue view <n> --comments`. If it's closed, or an open pull request already covers it, stop and say so.
- **Otherwise, it's a new bug:** look for duplicates with `gh issue list --state all --search "<key words>"`. Show a likely match and ask which to use with AskUserQuestion. If there's none, fill in `${CLAUDE_SKILL_DIR}/issue-template.md` from what the user said and create the issue with `gh issue create --title ... --label bug --assignee @me --body-file ...`. Title it as the change, in plain words, not the area. Don't invent steps or versions. Give the user the new number.

You need steps to reproduce (or a clear symptom) and the expected result. If either is missing, ask once with AskUserQuestion before any agent starts. Write 1 to 4 acceptance criteria from the issue.

## 2. Branch
1. `git status --porcelain --untracked-files=no`. If it prints anything, stop: the user has uncommitted work. Ask what to do with AskUserQuestion. Never stash, reset or commit it yourself.
2. If the current branch is already `fix/<n>-...`, use it. Otherwise `git fetch origin dev`, then `git switch --no-track -c fix/<n>-<slug> origin/dev`.
3. Note any untracked files already there (`git ls-files --others --exclude-standard`). They are not part of this change.

## 3. Fix
Start `bug-developer` in the foreground with the issue number, branch and criteria. If the cause is plainly hard from the start (timing, concurrency, several components), start it with `model: "opus"`.

If it returns `stuck`, start a new `bug-developer` once with `model: "opus"`, passing the first one's report. If that is stuck too, stop and report.

## 4. Test, only when risky
Skip the tester for an ordinary fix: the failing test and the suite already cover it.

Use `tester` when the user said `risky`, or the change touches any of: prompts or prompt templates, retrieval, guardrails or redaction, database schema, streaming or cancellation, model profiles, or more than about 150 lines outside tests.

Add `TUTOR EVAL` to its prompt only when the change can affect Ollama's answers or speed: `llm/`, `rag/`, prompt building or templates in `tutor/`, or `backend/profiles/`.

## 5. Review
Start one `diff-reviewer` with: slice name, `git diff HEAD -- <changed paths>`, the new files to read, the acceptance criteria as the spec, and a findings cap of 5. Pass `model: "opus"` if the change is in `llm/`, `rag/`, `tutor/`, `guardrails/`, `composition/`, `api/routes/`, `common/registry.py` or `common/providers.py`.

## 6. Fix rounds: 2 at most
Blocking: tester bugs, failed criteria, and `high` or `medium` review findings. Send them together to the **same** developer agent with SendMessage, so it doesn't read the code again. Then resume the same tester or reviewer, asking only whether those points are fixed.

`low` findings don't start a round. List them in the pull request. If something still blocks after 2 rounds, stop without a pull request and tell the user what is left.

## 7. Pull request
1. Run `bash .claude/scripts/check.sh changed` yourself. It must pass.
2. `git add` the change's files by name, and commit with one plain sentence in the repo's style. No Claude attribution.
3. Push the branch and open the pull request with `gh pr create --base dev`. Body: `Closes #<n>` first, then what was wrong, the fix, how it was tested, open `low` findings, and what a person should check. If the issue has a **PR plan** with several steps, build only the next step that has no merged PR: that PR's body starts `Part of #<n> (step k of m)` instead, and only the last step's starts `Closes #<n>`.
4. Never merge.

## 8. Report
In under 120 words: the pull request link, cause and fix, tests and eval numbers if run, anything for a person to check, and which agents ran with which model. If the change shows on screen, say that a screenshot must be added to the pull request by hand.
