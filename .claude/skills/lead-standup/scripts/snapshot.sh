#!/usr/bin/env bash
# Read-only morning snapshot of navgurukul/AI_tutor_offline for the team lead.
# Usage: snapshot.sh [SINCE]   SINCE is an ISO time; default: the newest brief's time, else 24 h ago.
# Changes nothing on GitHub. Runs `git fetch origin` so dev and branch lists are current.
set -uo pipefail

REPO=navgurukul/AI_tutor_offline OWNER=navgurukul NAME=AI_tutor_offline
main="$(git worktree list --porcelain | sed -n '1s/^worktree //p')"
lead_dir="$main/.claude/team-lead"

since="${1:-}"
if [[ -z "$since" ]]; then
  last="$(ls -1 "$lead_dir/briefs/"*.md 2>/dev/null | tail -1)"
  if [[ -n "$last" ]]; then since="$(date -u -r "$last" +%Y-%m-%dT%H:%M:%SZ)"
  else since="$(date -u -v-1d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '1 day ago' +%Y-%m-%dT%H:%M:%SZ)"; fi
fi
echo "# Snapshot $(date '+%Y-%m-%d %H:%M') (changes since $since)"

git -C "$main" fetch -q --prune origin 2>/dev/null || echo "! git fetch failed: branch and dev data may be stale"

# ---------- Pull requests ----------
echo; echo "## Open pull requests"
gh api graphql -f query="query{repository(owner:\"$OWNER\",name:\"$NAME\"){pullRequests(states:OPEN,first:50,orderBy:{field:CREATED_AT,direction:ASC}){nodes{
  number title isDraft createdAt updatedAt additions deletions reviewDecision mergeable headRefName body
  author{login} closingIssuesReferences(first:5){nodes{number}}
  reviewRequests(first:5){nodes{requestedReviewer{...on User{login}}}}
  latestReviews(first:5){nodes{author{login} state submittedAt}}
  reviewThreads(first:80){nodes{isResolved}}
  commits(last:1){nodes{commit{committedDate statusCheckRollup{state}}}}}}}}" \
  --jq '.data.repository.pullRequests.nodes[] |
    def days(t): ((now - (t|fromdateiso8601))/86400|floor);
    "#\(.number) \(.author.login)\(if .isDraft then " DRAFT" else "" end) · open \(days(.createdAt))d, last push \(days(.commits.nodes[0].commit.committedDate))d ago · +\(.additions)/-\(.deletions)"
    + " · closes: \(([.closingIssuesReferences.nodes[].number|"#\(.)"]|join(",")) as $c | if $c=="" then "NONE" else $c end)"
    + " · decision: \(.reviewDecision // "none")"
    + " · reviews: \(([.latestReviews.nodes[]|"\(.author.login)=\(.state)@\(.submittedAt[:10])"]|join(",")) as $r | if $r=="" then "none" else $r end)"
    + " · requested: \(([.reviewRequests.nodes[].requestedReviewer.login // empty]|join(",")) as $q | if $q=="" then "nobody" else $q end)"
    + " · open threads: \([.reviewThreads.nodes[]|select(.isResolved|not)]|length)"
    + " · CI: \(.commits.nodes[0].commit.statusCheckRollup.state // "none") · mergeable: \(.mergeable)"
    + "\n    \(.title)  [\(.headRefName)]"'

# ---------- Changes since ----------
d="${since:0:10}"
echo; echo "## Since $d"
echo "Merged PRs:";   gh pr list -R $REPO --state merged --search "merged:>=$d" --json number,title,author --jq '.[]|"  #\(.number) \(.author.login): \(.title)"'
echo "Closed issues:"; gh issue list -R $REPO --state closed --search "closed:>=$d" --json number,title --jq '.[]|"  #\(.number) \(.title)"'
echo "New issues:";    gh issue list -R $REPO --state all --search "created:>=$d" --json number,title,author,state --jq '.[]|"  #\(.number) \(.state) by \(.author.login): \(.title)"'
echo "Mentions of mayur-ng:"; gh search issues --repo $REPO --mentions mayur-ng --updated ">=$d" --json number,title --jq '.[]|"  #\(.number) \(.title)"' 2>/dev/null

# ---------- Issues ----------
echo; echo "## Open issues"
linked="$(gh pr list -R $REPO --state open --json number,closingIssuesReferences,body --jq '.[] | .number as $p | ([.closingIssuesReferences[].number] + ([.body|scan("(?i)(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?) #([0-9]+)")[]|tonumber])) | unique[] | "\(.)=#\($p)"' | tr '\n' ' ')"
gh issue list -R $REPO --state open --limit 200 --json number,title,assignees,labels,createdAt,updatedAt,body |
  jq -r --arg linked " $linked" '.[] |
    def days(t): ((now - (t|fromdateiso8601))/86400|floor);
    (.number|tostring) as $n |
    ([$linked|scan(" \($n)=(#[0-9]+)")[]]|join(",")) as $pr |
    "#\(.number) · \(([.assignees[].login]|join(",")) as $a | if $a=="" then "UNASSIGNED" else $a end)"
    + " · \(([.labels[].name]|join(",")) as $l | if $l=="" then "NO LABEL" else $l end)"
    + " · age \(days(.createdAt))d, idle \(days(.updatedAt))d · PR: \(if $pr=="" then "none" else $pr end)"
    + (if ((.body // "")|test("## (What and why|Steps to reproduce|What happens|Done when|Acceptance criteria)")) then "" else " · NO TEMPLATE" end)
    + "\n    \(.title)"'

# ---------- Load ----------
echo; echo "## Load per person (open issues assigned / open PRs authored / reviews requested)"
issues_json="$(gh issue list -R $REPO --state open --limit 200 --json assignees)"
prs_json="$(gh pr list -R $REPO --state open --json author,reviewRequests,reviewDecision)"
for who in mayur-ng YashMayekar surinder-nav VarshaRajput12 shyam-cmyk; do
  i=$(jq --arg w $who '[.[]|select([.assignees[].login]|index($w))]|length' <<<"$issues_json")
  p=$(jq --arg w $who '[.[]|select(.author.login==$w)]|length' <<<"$prs_json")
  c=$(jq --arg w $who '[.[]|select(.author.login==$w and .reviewDecision=="CHANGES_REQUESTED")]|length' <<<"$prs_json")
  r=$(jq --arg w $who '[.[]|select([.reviewRequests[].login? // empty]|index($w))]|length' <<<"$prs_json")
  echo "$who: issues $i · PRs $p (changes requested $c) · reviews requested $r"
done

# ---------- Branches and worktrees ----------
echo; echo "## Branches"
prs_all="$(gh pr list -R $REPO --state all --limit 300 --json headRefName,state,number)"
gh api graphql -f query="query{repository(owner:\"$OWNER\",name:\"$NAME\"){refs(refPrefix:\"refs/heads/\",first:100){nodes{name target{...on Commit{committedDate author{user{login} name}}}}}}}" \
  --jq '.data.repository.refs.nodes[]|"\(.name)\t\(.target.committedDate[:10])\t\(.target.author.user.login // .target.author.name)"' |
while IFS=$'\t' read -r br when who; do
  [[ "$br" == dev || "$br" == main ]] && continue
  st=$(jq -r --arg b "$br" '[.[]|select(.headRefName==$b)]|sort_by(.number)|last|if .==null then "no PR" else "\(.state) #\(.number)" end' <<<"$prs_all")
  [[ "$st" == OPEN* ]] && continue
  echo "remote $br · $st · last commit $when by $who"
done
git -C "$main" for-each-ref refs/heads --format='%(refname:short)%09%(upstream:track)' | while IFS=$'\t' read -r br track; do
  [[ "$br" == dev || "$br" == main ]] && continue
  st=$(jq -r --arg b "$br" '[.[]|select(.headRefName==$b)]|sort_by(.number)|last|if .==null then "no PR" else "\(.state) #\(.number)" end' <<<"$prs_all")
  [[ "$st" == OPEN* ]] && continue
  echo "local $br · $st${track:+ · $track}"
done
echo "Worktrees:"; git -C "$main" worktree list | sed '1d;s/^/  /'
echo "Main checkout: $(git -C "$main" branch --show-current) · uncommitted files: $(git -C "$main" status --porcelain | grep -vc '^??')"

# ---------- Deploy watch ----------
echo; echo "## Deploy watch (changes on origin/dev since $d)"
watch() { # label, paths...
  local label="$1"; shift
  local out; out="$(git -C "$main" log origin/dev --since="$since" --name-status --format='  %h %s' -- "$@" 2>/dev/null)"
  [[ -n "$out" ]] && { echo "$label"; echo "$out" | sed '/^$/d'; }
}
watch "Supabase migrations: run supabase db push" supabase/migrations
watch "Gateway functions: deploy each changed function" supabase/functions
watch "Online prompt text: run publish_prompt publish (#79)" backend/src/ai_tutor/tutor/templates
watch "API contract changed: tell whoever works on the frontend" docs/architecture/openapi.yaml
watch "Docs changed" docs ':!docs/architecture/openapi.yaml'
watch "Installer changed: next installer build needs a test" packaging/installer .github/workflows
echo "(nothing listed above means nothing to deploy)"

# ---------- CI ----------
echo; echo "## CI failures since $d"
gh run list -R $REPO --created ">=$d" --limit 50 --json workflowName,conclusion,headBranch,url \
  --jq '.[]|select(.conclusion=="failure")|"  \(.workflowName) on \(.headBranch): \(.url)"'
echo "(end)"
