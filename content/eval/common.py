"""Paths and settings shared by the evals, and the guards that keep the eval process itself free.

Import this first, so the guards apply before DeepEval is imported. The eval process never holds
a paid API key: the tutor backend it asks holds DeepSeek's (when a run compares DeepSeek), and the
judge is Claude Code, signed in with the claude.ai subscription (llm/claude_judge.py).
"""

import json
import os
from pathlib import Path

# No key in this process: DeepEval's own providers, its cloud (Confident AI), and Anthropic's API,
# which would bill the judge's calls instead of the subscription.
for key in ("AITUTOR_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "CONFIDENT_API_KEY"):
    os.environ.pop(key, None)
os.environ.update({
    "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
    "DEEPEVAL_DISABLE_DOTENV": "1",
    "DEEPEVAL_DISABLE_LEGACY_KEYFILE": "1",
    "DEEPEVAL_EVAL_MODE": "llm",
    "CONFIDENT_TRACING_ENABLED": "NO",
    "CONFIDENT_OPEN_BROWSER": "NO",
    "DEEPEVAL_PER_TASK_TIMEOUT_SECONDS_OVERRIDE": "600",
})

HOME = Path(__file__).resolve().parent
RESULTS = HOME / "results"
# The eval backend, started for the run (README.md), never the dev one on :8756.
API = os.environ.get("EVAL_API_URL", "http://127.0.0.1:8765")
LIBRARY = HOME.parents[1] / "backend" / "data" / "user-library.db"
# The eval backend's log folder (its AITUTOR_LOG_DIR in README.md): turns-backend.csv has each
# turn's interaction and cached prompt tokens, which the API does not return.
LOG_DIR = Path(os.environ.get("EVAL_LOG_DIR", HOME / ".data" / "logs-compare"))


def logged_turn(turn_id: str, wait_s: float = 3.0) -> dict:
    """The turn's row of the eval backend's turns-backend.csv: {} when it is not there (an older
    backend, or another log folder). The backend writes it on a thread, so it is waited for."""
    import csv
    import time

    path = LOG_DIR / "turns-backend.csv"
    deadline = time.monotonic() + wait_s
    while True:
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as file:
                for row in csv.DictReader(file):
                    if row.get("turn_id") == turn_id:
                        return row
        if time.monotonic() >= deadline:
            return {}
        time.sleep(0.2)


def token_counts(turn: dict) -> dict:
    """Prompt, cached prompt and answer tokens of a turn, and the interaction it was given."""
    row = logged_turn(turn["turn_id"])
    usage = turn.get("usage") or {}

    def number(value: object) -> int | None:
        return int(value) if isinstance(value, (int, str)) and str(value).isdigit() else None

    return {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "cached_prompt_tokens": number(row.get("cached_prompt_tokens")),
        "interaction": row.get("interaction") or None,
        "template_set": row.get("template_set") or None,
    }


def passages_of(turn: dict) -> list[str]:
    """The text of each passage a turn's answer was given. A turn's sources carry no text, so it
    is read from the library by book, page and heading."""
    import sqlite3

    with sqlite3.connect(f"file:{LIBRARY}?mode=ro", uri=True) as db:
        return [
            text
            for s in turn["sources"]
            for (text,) in db.execute(
                "select text from chunks where book_id = ? and page_start = ? and page_end = ? "
                "and heading = ?",
                (s["book_id"], s["page_start"], s["page_end"], s["heading"]),
            )
        ]


def load_golden(name: str) -> list[dict]:
    """golden/<name>.jsonl: one case per line; blank lines and # comments skipped."""
    path = HOME / "golden" / f"{name}.jsonl"
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip() and not line.lstrip().startswith("#"):
            try:
                cases.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise SystemExit(f"{path.name} line {number}: {error}") from None
    ids = [c["case_id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"{path.name}: a case_id is used twice")
    return cases
