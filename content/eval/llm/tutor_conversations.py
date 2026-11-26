"""Whole tutoring chats, scored turn by turn: does the tutor pick the right interaction, do what
the moment needs, and teach like a tutor? Run it once per prompt setup against the eval backend
(README.md), then compare the runs.

    uv run python -m llm.tutor_conversations --label deepseek-v2 --expect deepseek
    uv run python -m llm.tutor_conversations --label deepseek-v1 --expect deepseek --case CONV-03
    uv run python -m llm.tutor_conversations --report deepseek-v1 deepseek-v2

Each chat in golden/tutor_conversations.jsonl gets its own student profile (class, interests,
style) and one session, and is asked step by step as a student would type it. Each step is
scored with:
  Interaction     the backend picked the step's interaction (from its turns-backend.csv; no
                  judge). A reply to the tutor's question is checked only when the answer before
                  really ended with one (`needs`), so a model that did not ask is not blamed.
  StepFit         the reply does what this moment needs (the step's `expect`), by the judge
  TutorBehaviour  teaches like a tutor: answer first, simple English, why and an example, at
                  most one next step (llm/tutor_rubric.py), by the judge
and the prompt, cached prompt and answer tokens of each turn, and its time to the first word.
The interaction is code's, so it is the same with deepseek-v1; v1 only does not send it.
"""

import argparse
import json
import re
import statistics
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path

import httpx

# common first: its guards must run before DeepEval is imported.
from common import API, LOG_DIR, RESULTS, load_golden, token_counts

from deepeval.test_case import LLMTestCase

from llm.claude_judge import ClaudeCodeJudge
from llm.tutor_rubric import step_fit, tutor_behaviour

MODEL_PREFIX = {"ollama": "ollama:", "deepseek": "openai_compat:"}
PRACTICE = re.compile(r"(?:^|\n)\s*\**\s*Practice question\s*:", re.IGNORECASE)
WIDTH = 100
# What a good tutor does when the step's reply turns out to answer a practice question instead of
# a check-in: the tutor chose to end with one, so the student's reply is its answer.
PRACTICE_EXPECT = ("Treats the message as the answer to its practice question: does not say "
                   "right or wrong, explains the correct answer in two or three short sentences "
                   "so the student can compare, and offers one next step.")


def profile_for(client: httpx.Client, case: dict) -> str:
    """The chat's own profile, made once and set to the case's class, interests and style."""
    name = f"Eval {case['case_id']}"
    wanted = {"class": case["grade"], "interests": case.get("interests", []),
              "explain_style": case.get("explain_style")}
    for profile in client.get("/api/v2/profiles").json()["profiles"]:
        if profile["name"] == name:
            response = client.patch(f"/api/v2/profiles/{profile['profile_id']}", json=wanted)
            response.raise_for_status()
            return profile["profile_id"]
    response = client.post("/api/v2/profiles", json={"name": name, **wanted})
    response.raise_for_status()
    return response.json()["profile_id"]


def ask(client: httpx.Client, profile_id: str, session_id: str | None, body: dict) -> dict:
    path = (f"/api/v2/profiles/{profile_id}/sessions/{session_id}/turns" if session_id
            else f"/api/v2/profiles/{profile_id}/turns")
    for _ in range(24):
        response = client.post(path, headers={"Accept": "application/json"}, json=body)
        if response.status_code != 409:
            break
        print("      waiting: the backend is answering another question")
        time.sleep(5)
    response.raise_for_status()
    return response.json()


def matches(expected: str, got: str | None) -> bool:
    """"learning" is a teaching answer, with or without the practice question code asked for."""
    if expected == "learning":
        return got in ("learning", "learning_practice")
    return got == expected


def ended_with_question(answer: str | None) -> bool:
    return bool(answer) and answer.strip().split("\n\n")[-1].strip().endswith("?")


def asked_practice(answer: str | None) -> bool:
    return bool(answer and PRACTICE.search(answer.strip().split("\n\n")[-1]))


def transcript(history: list[tuple[str, str]], message: str) -> str:
    lines = [f"Student: {q}\nTutor: {a}" for q, a in history]
    return "\n\n".join([*lines, f"Student (latest message): {message}"])


def run_case(client: httpx.Client, case: dict, expect: str, judge: ClaudeCodeJudge | None,
             quiet: bool) -> list[dict]:
    profile_id = profile_for(client, case)
    session_id: str | None = None
    history: list[tuple[str, str]] = []
    rows = []
    print(f"\n{case['case_id']}  Class {case['grade']} {case['subject']}  "
          f"interests={case.get('interests') or '-'} style={case.get('explain_style') or '-'}"
          f"\n  {case['title']}")
    for number, step in enumerate(case["steps"], 1):
        last = history[-1][1] if history else None
        needs = step.get("needs")
        expected, wanted = step["interaction"], step["expect"]
        if needs == "question" and asked_practice(last):
            # The tutor ended with a practice question, not a check-in: the reply answers it.
            expected, wanted = "practice_answer", PRACTICE_EXPECT
        applies = (needs is None or (needs == "question" and ended_with_question(last))
                   or (needs == "practice" and asked_practice(last)))
        card = bool(step.get("card")) and asked_practice(last)
        body = {"question": step["message"], "subject": case["subject"],
                **({"practice_answer": True} if card else {})}
        turn = ask(client, profile_id, session_id, body)
        session_id = turn["session_id"]
        answer = turn["answer"] or ""
        tokens = token_counts(turn)
        right_model = turn["model"].startswith(MODEL_PREFIX[expect])
        scores = []
        if applies:
            got = tokens["interaction"]
            scores.append({"name": "Interaction", "score": float(matches(expected, got)),
                           "passed": matches(expected, got),
                           "reason": f"expected {expected}, got {got}"})
        if judge and right_model:
            test_case = LLMTestCase(input=transcript(history, step["message"]),
                                    actual_output=answer, expected_output=wanted)
            # A step whose moment did not happen (no question or practice question was asked)
            # has no expectation to fit: only how it teaches is scored.
            metrics = ((step_fit(judge),) if applies else ()) + (
                tutor_behaviour(judge, case["grade"]),)
            for metric in metrics:
                try:
                    metric.measure(test_case)
                    scores.append({"name": metric.name, "score": metric.score,
                                   "passed": metric.is_successful(), "reason": metric.reason})
                except Exception as error:  # one metric fails, not the run
                    scores.append({"name": metric.name, "score": None, "passed": False,
                                   "reason": f"{type(error).__name__}: {error}"})
        timings = turn.get("timings") or {}
        rows.append({"case_id": case["case_id"], "step": number, "message": step["message"],
                     "expected_interaction": expected, "checked": applies,
                     "card": card, "answer": answer, "model": turn["model"],
                     "right_model": right_model, "status": turn["status"],
                     "tokens": tokens, "timings": timings, "scores": scores})
        history.append((step["message"], answer))

        shown = "  ".join(f"{s['name']}={'ERR' if s['score'] is None else f'{s['score']:.2f}'}"
                          f"{'' if s['passed'] else '!'}" for s in scores)
        note = "" if applies else f"  (interaction not checked: no {needs} was asked)"
        model = "" if right_model else f"  [answered by {turn['model']}: not judged]"
        print(f"  {number}. {step['message'][:40]:<40} -> {tokens['interaction'] or '?':<15} "
              f"in {tokens['prompt_tokens']} cached {tokens['cached_prompt_tokens']} "
              f"out {tokens['completion_tokens']}  {shown}{note}{model}")
        for s in scores:
            if not s["passed"]:
                print(textwrap.fill(f"{s['name']}: {s['reason']}", WIDTH,
                                    initial_indent="       ", subsequent_indent="       "))
        if not quiet:
            for line in answer.splitlines():
                print(textwrap.fill(line, WIDTH, initial_indent="       | ",
                                    subsequent_indent="       | ") if line.strip() else "       |")
    return rows


def mean(values: list[float]) -> str:
    return f"{statistics.mean(values):.2f}" if values else "-"


def report(labels: list[str]) -> int:
    runs = []
    for label in labels:
        found = sorted(RESULTS.glob(f"tutor_{label}_*.json"))
        if not found:
            print(f"No tutor_conversations run for {label} in {RESULTS}")
            return 2
        runs.append(json.loads(found[-1].read_text(encoding="utf-8")) | {"file": found[-1].name})
    for run in runs:
        print(f"{run['label']}: {run['file']}")
    print(f"\n{'run':<14} {'Interact':>8} {'StepFit':>8} {'Tutor':>6} {'in tok':>7} "
          f"{'cached':>7} {'cache%':>7} {'out tok':>7} {'words':>6} {'TTFT med':>9}")
    for run in runs:
        rows = [r for r in run["rows"] if r["right_model"]]

        def scores(name: str) -> list[float]:
            return [s["score"] for r in rows for s in r["scores"]
                    if s["name"] == name and s["score"] is not None]

        def tokens(key: str) -> list[int]:
            return [r["tokens"][key] for r in rows if isinstance(r["tokens"].get(key), int)]

        prompt, cached = tokens("prompt_tokens"), tokens("cached_prompt_tokens")
        share = f"{100 * sum(cached) / sum(prompt):.0f}%" if prompt and cached else "-"
        ttft = [r["timings"]["ttft_ms"] / 1000 for r in rows
                if (r.get("timings") or {}).get("ttft_ms") is not None]
        words = [len(r["answer"].split()) for r in rows]
        print(f"{run['label']:<14} {mean(scores('Interaction')):>8} {mean(scores('StepFit')):>8} "
              f"{mean(scores('TutorBehaviour')):>6} {mean(prompt):>7} {mean(cached):>7} "
              f"{share:>7} {mean(tokens('completion_tokens')):>7} "
              f"{statistics.mean(words) if words else 0:6.0f} "
              f"{statistics.median(ttft) if ttft else 0:8.1f}s")
    print("\nScores are 0-1 (Interaction: share of checked steps right). Tokens are means per turn.")

    print(f"\n{'step':<11} {'message':<34}" + "".join(f" | {r['label'][:12]:<12} fit tut  in"
                                                       for r in runs))
    keys = list(dict.fromkeys((r["case_id"], r["step"]) for run in runs for r in run["rows"]))
    for case_id, step in keys:
        cells, message = [], ""
        for run in runs:
            row = next((r for r in run["rows"] if (r["case_id"], r["step"]) == (case_id, step)),
                       None)
            if row is None:
                cells.append(f" | {'-':<12} {'':>3} {'':>3} {'':>4}")
                continue
            message = row["message"]
            got = {s["name"]: s["score"] for s in row["scores"]}

            def short(name: str) -> str:
                value = got.get(name)
                return "-" if value is None else f"{value:.1f}"

            mark = ("ok" if got.get("Interaction") == 1.0 else
                    "WRONG" if "Interaction" in got else "n/a")
            cells.append(f" | {(row['tokens']['interaction'] or '?')[:9] + ' ' + mark:<12} "
                         f"{short('StepFit'):>3} {short('TutorBehaviour'):>3} "
                         f"{row['tokens']['prompt_tokens'] or '-':>4}")
        print(f"{case_id}.{step:<4} {message[:34]:<34}" + "".join(cells))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Score whole tutoring chats, turn by turn.")
    parser.add_argument("--label", help="this setup's name in the results, e.g. deepseek-v2")
    parser.add_argument("--expect", choices=sorted(MODEL_PREFIX), default="deepseek",
                        help="the model every answer must come from to be judged")
    parser.add_argument("--golden", default="tutor_conversations",
                        help="a file in golden/, no .jsonl")
    parser.add_argument("--case", nargs="+", default=[], help="only these case ids")
    parser.add_argument("--judge-model", default="sonnet", help="Claude Code's --model")
    parser.add_argument("--no-judge", action="store_true",
                        help="interactions and tokens only, no judge calls")
    parser.add_argument("--quiet", action="store_true", help="do not print the answers")
    parser.add_argument("--report", nargs="+", metavar="LABEL",
                        help="compare the latest runs of these labels instead of running")
    args = parser.parse_args()
    if args.report:
        return report(args.report)
    if not args.label:
        parser.error("--label is required to run")

    cases = [c for c in load_golden(args.golden) if not args.case or c["case_id"] in args.case]
    if not cases:
        print("No case matches.")
        return 2
    if not (LOG_DIR / "turns-backend.csv").parent.exists():
        print(f"Note: no backend log folder at {LOG_DIR}; interactions and cached tokens will be "
              "empty. Set EVAL_LOG_DIR to the backend's AITUTOR_LOG_DIR.")
    judge = None if args.no_judge else ClaudeCodeJudge(args.judge_model)
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"tutor_{args.label}_{datetime.now():%Y%m%d_%H%M%S}.json"
    run = {"label": args.label, "expect": args.expect, "golden": args.golden,
           "judge": judge.get_model_name() if judge else None,
           "started": datetime.now().isoformat(timespec="seconds"), "rows": []}
    with httpx.Client(base_url=API, timeout=300) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError:
            print(f"The eval backend is not running at {API}: README.md says how to start it")
            return 2
        for case in cases:
            run["rows"].extend(run_case(client, case, args.expect, judge, args.quiet))
            path.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {path}" + (f"   judge calls={judge.calls}" if judge else ""))
    print(f"Compare: uv run python -m llm.tutor_conversations --report <label> {args.label}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
