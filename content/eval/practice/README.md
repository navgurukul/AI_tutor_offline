# Practice answer set (DRAFT, needs a teacher's review)

`cases.jsonl` holds 40 practice questions for Classes 6 to 10, each with the short answer an
answer key would hold and 4 to 7 student replies, labelled `right`, `partly`, `wrong` or
`off_topic`. The labels were drafted without a teacher; a teacher should check every one, and
add replies in Hinglish and with spelling slips as students really write them.

What it checks: the app marks a reply right only when code proves it
(`ai_tutor.tutor.practice.proves_right`). The backend test
`tutor/tests/test_practice_cases.py` runs every reply through that code and fails if **any
reply not labelled `right` is marked right**. A right reply that is not marked is allowed: the
student is shown the answer and checks it themselves, which costs nothing.

What it does not check: whether DeepSeek writes a correct key. Check that by hand, online,
in `backend/logs/backend.log`: `practice.key_made`, `practice.short_answer_dropped`.
