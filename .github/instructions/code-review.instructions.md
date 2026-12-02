---
applyTo: "**"
excludeAgent: "cloud-agent"
---

# Reviewing this repository

Keep reviews short. Comment only where something can go wrong for a student or for the team.

**Comment on:**
- bugs, crashes and lost or corrupted data
- security problems
- privacy:
  - Student text or personal details must not reach DeepSeek, the logs or any other service unfiltered. Text sent online goes through `Redactor` (`backend/src/ai_tutor/guardrails/redact.py`).
  - Interests, study notes and memories are sent online only when the student agreed: `StudentProfile.agreed_to_personal`.
- a change in behaviour that has no test

**Don't comment on:**
- style, naming or formatting
- the wording of comments
- refactoring ideas

**Skip these files:** `backend/uv.lock`, `content/eval/uv.lock`, `frontend/pnpm-lock.yaml`.

**Format:**
- At most 5 comments, most serious first.
- Each comment says what goes wrong, when it happens, and the smallest fix.
- No summary of the PR, and no praise.
- If nothing is serious, reply only "No high-severity issues found."
