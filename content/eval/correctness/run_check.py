"""Asks the running tutor each misconception question; writes report.md to review."""

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000") + "/api/v2"


_NEGATION = re.compile(
    r"\b(?:not|no|never|don't|doesn't|do not|does not|isn't|aren't)\b"
)


def states(answer: str, flag: str) -> bool:
    """The answer states the flag, not its denial: "they do not cancel" does not state
    "cancel", nor "never act on the same object" "same object"."""
    answer = answer.replace("\u2019", "'")  # "don’t" as "don't"
    # Only the explanation is checked: the practice question asks, it does not claim.
    answer = re.split(r"practice question", answer, maxsplit=1, flags=re.I)[0]
    for found in re.finditer(re.escape(flag), answer):
        before = " ".join(answer[: found.start()].split()[-4:])
        if not _NEGATION.search(before):
            return True
    return False


def call(method: str, path: str, body: object | None = None) -> object:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        text = response.read()
    return json.loads(text) if text else None


def main() -> None:
    online = call("GET", "/online")
    if online and online.get("online"):  # type: ignore[union-attr]
        # Automated checks call Ollama only; DeepSeek is checked by hand.
        sys.exit(
            "Online is on, so DeepSeek would answer. Switch Online off and run again."
        )
    cases = [
        json.loads(line)
        for line in (HERE / "misconceptions.jsonl").read_text().splitlines()
    ]
    profile = call(
        "POST",
        "/profiles",
        {"name": f"Correctness {int(time.time()) % 100000}", "class": 9},
    )
    pid = profile["profile_id"]  # type: ignore[index]
    call("PATCH", f"/profiles/{pid}", {"onboarded": True})
    rows, flagged, missing = [], 0, 0
    try:
        for case in cases:
            started = time.time()
            turn = call(
                "POST", f"/profiles/{pid}/turns", {"question": case["question"]}
            )
            answer = turn["answer"] or ""  # type: ignore[index]
            low = answer.lower()
            has = [any(word in low for word in group) for group in case["must_mention"]]
            flags = [flag for flag in case["red_flags"] if states(low, flag)]
            flagged += bool(flags)
            missing += not all(has)
            rows.append((case, turn, answer, has, flags, time.time() - started))
            print(
                f"{case['id']}: {'RED FLAG ' if flags else ''}"
                f"{'MISSING ' if not all(has) else ''}{time.time() - started:.0f}s"
            )
    finally:
        call("DELETE", f"/profiles/{pid}")
    model = rows[0][1]["model"] if rows else "?"  # type: ignore[index]
    lines = [
        "# Correctness check report (for a teacher to review)",
        "",
        f"Model: `{model}`  ·  {len(rows)} questions  ·  red flags in {flagged}  ·  "
        f"missing a key idea in {missing}",
        "",
        "Red flags and missing ideas are word checks only: read every answer.",
        "",
    ]
    for case, _turn, answer, has, flags, seconds in rows:
        status = (
            "🚩 red flag"
            if flags
            else ("⚠️ key idea missing" if not all(has) else "looks ok")
        )
        lines += [
            f"## {case['id']}: {status}",
            "",
            f"**Q:** {case['question']}",
            "",
            "\n".join("> " + line for line in answer.splitlines() if line.strip()),
            "",
            f"Key ideas found: {has}  ·  red flags: {flags or 'none'}"
            f"  ·  {seconds:.0f}s",
            "",
        ]
    name = sys.argv[2] if len(sys.argv) > 2 else "report.md"
    (HERE / name).write_text("\n".join(lines), encoding="utf-8")
    seconds = [row[5] for row in rows]
    print(
        f"{name} written: red flags {flagged}, missing {missing} of {len(rows)}; "
        f"average {sum(seconds) / max(len(seconds), 1):.1f}s, slowest {max(seconds, default=0):.1f}s"
    )


if __name__ == "__main__":
    main()
