---
name: review-pr
description: Peer-review a teammate's pull request on navgurukul/AI_tutor_offline end to end. Read it, test it in a scratch copy and write a short paste-ready review comment. After the user approves, post the review, open follow-up issues, close the issues it implements, squash-merge into dev, and draft a short Slack message for the team. Use this whenever the user says "review PR 55", "check #56", "re-review the PR", "approve and merge #57", or pastes a pull request link from this repo, even without the word "skill". Not for reviewing your own uncommitted changes (that is /review-feature).
argument-hint: "<PR number> [re-review]"
allowed-tools: Bash(gh pr view *) Bash(gh pr diff *) Bash(gh pr list *) Bash(gh pr checks *) Bash(gh issue view *) Bash(gh issue list *) Bash(git log *) Bash(git show *) Bash(git diff *) Bash(bash .claude/skills/review-pr/scripts/pr-copy.sh *)
---

Request: $ARGUMENTS

The user reviews as a peer: they decide, and nothing reaches GitHub or Slack until they approve the exact text. Reading, testing and drafting happen without asking. Posting, issues, merging and cleanup happen only after the user's go-ahead, and only the actions they approved.

Several PRs at once: one session each, opened with `bash .claude/scripts/review-parallel.sh N M …` from the repo root. Don't review them one after another in a single session.

Before starting, read the memory notes `pr-review-style`, `contribution-guide` and `branch-cleanup-routine`. Also read `pr<N>-review` if it exists, and the note for any closed PR this one replaces.

## 1. Read the pull request
- `gh pr view <N> --json number,title,author,baseRefName,headRefName,headRefOid,state,isDraft,mergeable,mergeStateStatus,additions,deletions,changedFiles,body,reviewDecision,closingIssuesReferences,commits,files`
- Comments, reviews and open review threads. Threads need GraphQL: `gh api graphql -f query='query{repository(owner:"navgurukul",name:"AI_tutor_offline"){pullRequest(number:<N>){reviewThreads(first:50){nodes{id isResolved path line comments(first:5){nodes{author{login} body}}}}}}}'`
- **The issues it implements.** Use `closingIssuesReferences`. If that is empty, look for the author's open issues that match (`gh issue list --author <login>`, or `--search`). Read them. A fix you suggest must not undo what the issue asks for. For example, #46 asked that any Your turn card can be answered, so "lock earlier cards" was the wrong fix.
- **Earlier reviews.** If memory has a note for this PR, or for a closed PR it replaces (for example #53 → #54), carry over the findings that still apply. On a re-review, diff from the commit reviewed last and check each earlier finding.
- `gh pr diff <N>`. For large files, read the PR head in the copy (step 2), not the whole diff at once.

## 2. Copy and test it
Never check out the PR in the main checkout: another session often works there.

```bash
bash .claude/skills/review-pr/scripts/pr-copy.sh setup <N> <scratchpad>/pr<N>
bash .claude/skills/review-pr/scripts/pr-copy.sh test <scratchpad>/pr<N>   # changed | backend | frontend
```

`setup` fetches the PR with the team account, makes a detached worktree, links `frontend/node_modules`, and clones `backend/models`. `test` runs the checks for the sides that changed and prints one PASS/FAIL line each. The backend suite takes about 4 minutes, so run it in the background while you read. A failure counts against the PR only if it also passes on dev; say which.

## 3. Review
Hunt for bugs a student would meet. Style, naming and nits come last.
- **Follow each suspect across the stack.** In the #54 review, the high finding started in `ChatPage.tsx`, went through the turn request, and ended at the backend's `PRACTICE_NOTE`. Read the backend code before you call a frontend behaviour right or wrong.
- **Read what the PR deletes.** Removed guards and comments that state a rule ("Never under a support card") are where regressions hide.
- **Offline first.** Offline is the main mode. Check what each new path does with no answer key, no gateway and no internet.
- **Severity.**
  - High: a student sees wrong content, loses work, has private data leave the laptop, or the app breaks.
  - Should fix: real but contained.
  - Nits: wording, naming, tests that check the wrong thing, contribution-guide gaps (`Closes #` or `Part of #`, plain-sentence title, about 500 lines; a PR well over that should have been split into PR-plan steps).
  - If something breaks only setup scripts, not the app, say so: it decides whether the PR can merge first.
- Give exact `file:line` refs from the PR head, and confirm each claim in the code. Don't report what you haven't traced.

## 4. Write the comment and stop
Write the comment for the PR author and the team, ready to paste:

```markdown
**Review of <short sha>**

<One line: checks run and results. One line on what works well, if anything does.>

### High
**<The defect in one sentence.>** <Path from trigger to what the student sees, with file:line refs.> <Why.>
<Fix: what to change, consistent with the PR's issue.> Please add a test that fails without the fix.

### Should fix
- **<Short title>.** <What happens, where, the fix in one sentence.>

### Nits
- <One line each.>
```

Leave out empty sections. If there is nothing high, say so in one line.

In chat, start with one line naming the audience. Then the comment, then your recommendation:
- **A high finding:** "Request changes". Merge after the fix and a re-review.
- **Otherwise:** "Approve and merge". Should-fix items become issues.

End with one question naming the action, for example: *Post this as a Request changes review on PR #N?* Save the memory note (step 8) now, so the review survives even if nothing is posted.

## 5. After approval: Request changes
1. `gh pr review <N> --request-changes --body-file <file>` with the approved text.
2. Update the memory note and stop. No issues and no merge, unless the user asks.

## 6. After approval: approve and merge
The user may merge despite a high finding, for example because the feature doesn't reach students yet. Then the findings become issues before the merge.

1. **Follow-up issues.** Make one issue per high finding. Should-fix findings get one or two issues: small related fixes that one PR would make can share an issue. Nits stay in the comment. Search for duplicates first (`gh issue list --state all --search`).
   - Fill in `.claude/skills/bugfix/issue-template.md`, so `/bugfix` can pick the issue up later. Fill in its PR plan: one step unless the fix is big.
   - First line: "Found in the review of #N." Add a Notes section with the suggested fix and file refs.
   - Title it as the change, in plain words. Use `--label bug`, and assign the PR author unless the user names someone else.
2. **Update the comment.** Open with "Approving so this can merge now; the fixes are tracked in #A (high), #B…". Swap each "Fix:" for its issue number. Tell the user what changed from the text they approved.
3. **Link the issues it implements.** If the body has no `Closes #`, prepend `Closes #X` lines with `gh pr edit <N> --body-file`, so they close on merge and the author gets the points. Mention it in the comment's nits.
4. **Check the head.** If `headRefOid` moved since your review, review the new commits first.
5. `gh pr review <N> --approve --body-file <file>`
6. **Resolve open threads.** dev's ruleset needs 1 approval and every thread resolved, and allows squash merges only. A push dismisses old approvals. For a bot thread (Copilot) that a finding or issue covers, reply "Tracked in #X" (`addPullRequestReviewThreadReply`) and resolve it (`resolveReviewThread`). For a teammate's thread or a new point, ask the user first.
7. **Merge.** Run `gh pr merge <N> --squash --match-head-commit <sha> --subject "<plain sentence for the student or developer> (#N)" --body $'Closes #X…\n\nFollow-ups from review: #A, #B.'`. The `$'…'` quoting turns `\n` into line breaks. No Claude attribution.
8. **Check.** The PR shows `MERGED`, the linked issues are `CLOSED` (if one isn't, close it with "Done in #N"), and GitHub deleted the branch.

## 7. Slack message
The user posts the message as themselves, to teammates they work with every day. Write it as the user would type it: first person, talking to the PR author directly. Don't write an announcement about them. "I've merged your #54" lands as a person; "#54 from Varsha is in dev" reads like a bot posting about her to the channel.
- **Open to the author by name**, as `@Name`, so the user can turn it into a Slack mention. Say what you (the user) did: reviewed it, merged it, closed which issues.
- **One specific, honest line on what's good**, taken from the review. Not generic praise.
- **The follow-ups, framed as asks.** "I found a few things while reviewing and opened issues for you". Give the issue number and the problem in plain words a student would recognise. No file names or code. Mark which one matters most.
- **Speak to anyone else directly.** If another open PR touches the same area, write "@Yash, your #56…", not "Yash's #56".
- **End on the last ask.** No thank-you, no "happy to help" or "ping me": both are implied, since the user leads the team. Don't name Slack as the channel; it's the only one.
- Keep it to about 50–100 words, with at most one emoji. No headings, no bold, no report tone.

Give it in chat for the user to paste. Post it only if the user names a channel and asks you to. Then read the channel's topic first, as the Slack connector's instructions say.

Example:
> Hey @Varsha, I've merged your #54 into dev and closed #45 and #46. Having the book and model on one line reads much better, and the collapsible Your turn cards work nicely 🙌
> I found a few things while reviewing and opened issues for you:
> • #57 is the important one: if a student answers an older Your turn card, the tutor explains the latest question instead. Offline it happens every time.
> • #58: in older chats, a Your turn card can show up under a support card.
> • #59: after a long answer, the new Your turn card doesn't scroll into view.
> @Yash, your #56 changes the practice prompts too, so it'd help if you two sync on #57.

## 8. Wrap up
- `bash .claude/skills/review-pr/scripts/pr-copy.sh remove <N> <scratchpad>/pr<N>`
- **Memory.** Write or update `pr<N>-review.md`:
  - which commit you reviewed, on what base, and the test counts
  - the findings, each with its issue number
  - the outcome (posted, merged, or waiting for a fix)
  - Add one line to `MEMORY.md`.
- **Branch cleanup.** Follow `branch-cleanup-routine`: list the local branches, GitHub branches and worktrees that can now go, and ask before deleting any. Before switching the main checkout off a branch, check `git status`: uncommitted edits mean another session may be working there.
- **Report** in under 100 words: what was posted, the issues with their assignees, the merge commit, and the Slack draft.
