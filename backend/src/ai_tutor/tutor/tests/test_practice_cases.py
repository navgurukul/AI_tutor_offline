"""The draft practice set (content/eval/practice): no reply that is not right is marked right."""

import json
from pathlib import Path

from ai_tutor.tutor.practice import proves_right

CASES = Path(__file__).resolve().parents[5] / "content" / "eval" / "practice" / "cases.jsonl"


def test_no_wrong_partly_or_off_topic_reply_is_ever_marked_right() -> None:
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line]
    falsely_right = [
        (case["id"], reply["text"])
        for case in cases
        for reply in case["replies"]
        if reply["label"] != "right" and proves_right(reply["text"], case["short_answer"])
    ]
    missed = [
        (case["id"], reply["text"])
        for case in cases
        for reply in case["replies"]
        if reply["label"] == "right" and not proves_right(reply["text"], case["short_answer"])
    ]

    assert len(cases) == 40
    assert falsely_right == []
    # Shown the answer instead, which is safe; kept small so marking stays useful.
    assert len(missed) <= 10, missed
