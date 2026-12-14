---
name: lead-standup
description: The team lead's morning routine for navgurukul/AI_tutor_offline. Reads open issues, pull requests, branches, gateway migrations, docs and CI, plus the lead's own to-do list, then writes a short brief and proposes who works on what today (Yash, Surinder, Varsha, Shyam, Mayur). After the user approves, assigns issues, requests reviewers, files issues from the to-do list and drafts a Slack message. Use when the user says "standup", "start the day", "good morning", "morning brief for the team", "who should work on what", "allocate work", or "wrap up the day" (wrap mode). Not for reviewing one PR in depth (that is /review-pr).
argument-hint: "[wrap] [since YYYY-MM-DD]"
allowed-tools: Bash(bash .claude/skills/lead-standup/scripts/snapshot.sh *) Bash(gh pr view *) Bash(gh pr list *) Bash(gh pr diff *) Bash(gh pr checks *) Bash(gh issue view *) Bash(gh issue list *) Bash(gh search *) Bash(git log *) Bash(git branch *) Bash(git worktree list*)
---

Request: $ARGUMENTS

**Never write an issue or PR number alone.** Mayur can't recall work from a number. Everywhere (brief, chat, Slack draft, to-do list, questions), write `#N` followed by its title or a short description of a few words, for example "#78 Make it simpler targets the chosen answer". A short description must say what the student or developer sees, not the area.

**Use real accounts.** Assign and request reviews by the GitHub login in `team.md`, never a guessed one. If someone new appears, look them up with `gh api users/<login>` and add them to `team.md`.

You act as the team lead's chief of staff. The user, Mayur, is the lead and decides. Reading, analysing, drafting and editing the files in `.claude/team-lead/` happen without asking. Anything that reaches GitHub or Slack happens only after the user approves the exact list, and only the items they approved.

## 0. Load context
- `.claude/team-lead/team.md`: who is good at what, who owns what, availability, review pairing.
- `.claude/team-lead/todo.md`: the lead's own list.
- The newest file in `.claude/team-lead/briefs/`: what was planned yesterday. Compare against it.
- Memory notes `contribution-guide`, `pr-review-style`, `branch-cleanup-routine`, `slack-drafts-in-users-voice`, and `pr<N>-review` for each open PR that has one.

- **Reviews ready.** Drafts in `.claude/team-lead/reviews/` that haven't been posted (no mayur-ng review at that head commit) go under "Needs you" with their recommendation.
- **Slack.** Read the channels listed in `team.md` through the Slack plugin (`mcp__plugin_slack_slack__*`, read-only tools only): search `from:<@ID> after:<last brief date>` for each of the four, sorted by time, and read the team group DM. Also note leave and half days from #proj-ai-learning-labs and skip those people when allocating. If the tools fail, use what Mayur pastes, or ask once and go on without it. Never send, schedule or react through the plugin without Mayur's OK of the exact text.

## 1. Snapshot
```bash
bash .claude/skills/lead-standup/scripts/snapshot.sh            # since the last brief
bash .claude/skills/lead-standup/scripts/snapshot.sh 2026-12-08T00:00:00Z
```
It is read-only apart from `git fetch`. Open an issue or PR (`gh issue view N --comments`, `gh pr view N`) only where the snapshot is not enough to decide the next step. Don't read diffs in depth: that is /review-pr's job.

## 2. Work out the day
**Pull requests first, because they unblock people.** For each open PR, name the next step and who takes it:
- Changes requested: the author fixes before starting anything new.
- No review after one working day: pick a reviewer by `team.md`'s pairing, never the author, spreading reviews evenly.
- Approved with threads resolved: Mayur merges (suggest `/review-pr N`).
- Missing `Closes #`, over about 500 lines, Copilot threads unanswered, or merge conflicts: say so in one line.

**Issues.**
- In progress: an open PR or a pushed branch. Stalled: idle more than two working days with no PR. Ask the owner, don't reassign.
- Triage gaps: no owner, no label, no template, the `invalid` label, or a duplicate. Propose the fix.
- A PR that fixes an issue without linking it (for example #78 and #67) gets a "link it" ask.

**The lead's own work.**
- Every to-do item: still needed, done (the snapshot shows it), or waiting.
- Team work on the list becomes an issue, filed from `.claude/skills/bugfix/issue-template.md` or the feature template in the contribution guide, titled as the change in plain words.

**Deploys and hygiene** from the snapshot's deploy watch and branch sections:
- A migration means `supabase db push`, a changed function means a deploy, a changed prompt template means `publish_prompt publish`.
- Only Mayur can do these, and you can't see whether they were done. Ask once, then record the answer in the to-do list so it isn't asked again.
- List branches and worktrees that can go, following `branch-cleanup-routine`. Never delete a teammate's branch without asking.
- Failed CI runs: one line each.

## 3. Allocate
Give each person one main thing for today, plus at most one review. Work in this order:
1. Fixes to their own PRs that have changes requested.
2. Reviews waiting on them.
3. High bugs a student meets, offline first.
4. Their open assigned issues, oldest first.
5. New unassigned work that fits `team.md`.

Rules:
- **Match by strength.** Answer quality, prompts, retrieval and speech go to Yash. Backend, contract and gateway go to Surinder. Screens and chat UI go to Varsha and Shyam. Small backend tasks can go to Varsha or Shyam when the frontend queue is light.
- **Limit load.** At most two open assigned issues per person. Don't add to anyone who has a PR with changes requested, beyond that fix.
- **Keep owners.** Never move an assigned issue without the user's say.
- **Grow people.** Once in a while, give a stretch task with a named buddy, for example Shyam on a small backend fix with Surinder reviewing. Mark it "stretch".
- **Split work into PRs that merge on their own.** Every new issue gets a `## PR plan`: one step for a small fix, 2–4 steps for work over about a day or about 300 lines. Each step is one PR that leaves dev working; earlier PRs say `Part of #N`, the last `Closes #N`. Keep one issue, not sub-issues. Work over 2–3 days also gets a parent checklist. (Mayur, 2026-12-11: small PRs merge and get reviewed faster, and each merged PR counts on the leaderboard. Never split just to add PRs.)
- **Skip absences.** Anyone marked away in `team.md` gets nothing.
- **Mayur's own load.** Mayur reviews, merges, deploys and makes decisions. His coding runs through his Claude agents: pick at most two issues for them, using the agent file's criteria. For each, give the worktree and the `/bugfix N` or `/feature N` command, and say whether he needs to check something by hand.

## 4. Write the brief
The brief is data first, rendered two ways. Write `.claude/team-lead/briefs/YYYY-MM-DD.json`, copying the shape of the newest earlier brief's JSON:
- `headline`: the day's finding in one sentence.
- `figures`: four counts, and mark the one that needs action as `hot`.
- `since_summary`: lists for merged and new.
- `people`: one row per person, with `first`, `main` and `review`, each plus a `_note`, and `status` set to free, busy, full, lead or away.
- `prs`, using the stages changes, review, approved and draft.
- `needs_you` and `actions`. The board shows them first, in a dark "desk" band, so keep them to what Mayur must decide today.
- `watch`: each entry has a `level` of risk (red), stale (orange) or info (hollow).
- `deploys`: a `status` containing "done" shows as ticked; anything else shows as "confirm".
- `branches`: each entry has a `verdict` of go (can be deleted), ask or keep.
- `agents`: Mayur's Claude agent runs, each `{"ref", "command", "why", "check"}`. `command` is the worktree and the `/bugfix` or `/feature` line. `check` is what Mayur must try by hand, or "tests cover it".
- `slack`: what yesterday's Slack changes, each `{"who", "said", "refs", "action"}`. `said` paraphrases the message in a short line, and `action` says what the brief does about it.
- `extra_refs`: any number that appears only in free text.

Every issue or PR is an object `{"n", "kind": "issue"|"pr", "title", "short"}`. `short` is up to about eight words.

Render it:
```bash
python3 -I .claude/skills/lead-standup/scripts/render_brief.py .claude/team-lead/briefs/YYYY-MM-DD.json
```
The renderer writes `.md` (tables, for chat) and `.html` (the visual board) beside the JSON. It adds the short title to every bare `#N` in free text, and refuses to render if a number has no title. Fix the JSON and rerun.

Publish the HTML to the same page every day, so the link never changes:
1. Read the slug in `.claude/team-lead/brief-artifact.json`.
2. Call `get_artifact` for its live version.
3. Call `publish_files` with that slug and `base_version`, sending the `.html` as `index.html` and a label of the date. If the file is missing, create the page with title "Team standup board" and save the new slug there.

In chat, give the board's link first. Then show the markdown's most useful tables: Who does what today, Your Claude agents, Needs you, and Proposed GitHub actions. The full markdown stays in the file.

End with one question that names the actions with their titles, for example: *Apply actions 1–3: ask Shyam to review #77 MITRA name and icon, ask Surinder to review #78 Make it simpler, and assign #72 Remove the first-chat API to Shyam?* The user may approve some by number. The board has tick boxes and a "Copy my OK" button, so the approval may arrive as "Apply actions 1 (Request a review from Shyam #77); 6 (… #35) from the YYYY-MM-DD standup". Apply what each label says. If a label disagrees with that number in today's JSON, or the action is already done on GitHub, say so and don't repeat it.

## 5. After approval
Run only the approved actions:
- Assign: `gh issue edit N --add-assignee <login>`
- Reviewer: `gh pr edit N --add-reviewer <login>`
- Label: `gh issue edit N --add-label <label>`
- New issue: `gh issue create --title … --body-file … --label … --assignee …`. Search for duplicates first with `gh issue list --state all --search`.

Comment on an issue or PR only with text the user approved. Never merge, close, push or delete from this skill: merging goes through /review-pr.

Then update `todo.md`:
- Move done items to Done with the date.
- Swap each filed item's note for its issue number.
- Add new items the user mentioned.
- Keep Done to the last 14 days.

## 6. Slack draft
Write one message for the team channel in Mayur's voice, following `slack-drafts-in-users-voice`:
- Use first person. Address each person as `@Full Name` using the Slack name in `team.md` (for example `@Shyam Ponnada`), so Mayur can re-pick the mention when he pastes. Give each person one line, with the issue number, its short title and the ask in words a student would recognise.
- Frame the work as asks. No thank-yous and no offers to help: both are implied between teammates and from the lead. Don't name the channel either ("on Slack", "as you said in Slack"); Slack is the team's only channel.
- Keep it to 80–150 words, with at most one emoji.

Give it in chat to paste. Post it only if the user names a channel and asks.

## Wrap mode (`/lead-standup wrap`)
Run the snapshot since this morning's brief, then report:
- what moved against the plan
- who has unpushed or unreviewed work
- reviews older than a day
- to-do items to carry over

Add a `wrap` list to today's JSON (each entry is a sentence and its refs), render it again and republish the board. Propose GitHub actions only if something is blocking tomorrow.
