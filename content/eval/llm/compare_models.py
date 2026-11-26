"""Asks the tutor each golden question and scores the answer with DeepEval, for one model setup:
run it once against a backend answering with Ollama and once against one answering with
DeepSeek (README.md has both commands), then compare the runs with `llm.compare_report`.

    uv run python -m llm.compare_models --label ollama      --expect ollama
    uv run python -m llm.compare_models --label deepseek-v1 --expect deepseek
    uv run python -m llm.compare_models --label deepseek-v1 --expect deepseek --case NUM-001
    uv run python -m llm.compare_models --label ollama --expect ollama --no-judge   (timing only)

The questions go through the tutor's own API, so each model reads the prompt it reads in the app
(poc-v1 for Ollama, deepseek-v1 for DeepSeek) with its own textbook passages. `--expect` checks
which model wrote every answer: a DeepSeek run whose answer came from Ollama (the hybrid model's
fallback) is marked and left unscored, rather than mixed into DeepSeek's scores.

Scores, by Claude Code as the judge (llm/claude_judge.py), the same judge for every run:
  Correctness      states the required facts, contradicts nothing in the reference answer
  AnswersQuestion  answers what was asked
  GradeFit         at the student's class level
  Faithfulness     DeepEval's: nothing that contradicts the passages the tutor was given
  SourceRecall     the golden page among those passages (no judge)
  TutorBehaviour   teaches like a tutor, not a doubt solver: answer first, simple English, why
                   and an example, at most one useful next step (llm/tutor_rubric.py)
and, from the backend, the time to the first word (TTFT) and to the end of the answer, and the
prompt, cached prompt and answer tokens with the interaction the turn was given (its log).
"""

import argparse
import json
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path

import httpx

# common first: its guards must run before DeepEval is imported.
from common import API, RESULTS, load_golden, passages_of, token_counts

from deepeval.metrics import FaithfulnessMetric, GEval
from deepeval.test_case import LLMTestCase, SingleTurnParams

from llm.claude_judge import ClaudeCodeJudge
from llm.tutor_rubric import tutor_behaviour

INPUT, OUTPUT, EXPECTED = (SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                           SingleTurnParams.EXPECTED_OUTPUT)
MODEL_PREFIX = {"ollama": "ollama:", "deepseek": "openai_compat:"}
WIDTH = 100


def profile_for(client: httpx.Client, grade: int) -> str:
    """One eval profile per class, reused across runs (names are unique)."""
    name = f"Eval class {grade}"
    for profile in client.get("/api/v2/profiles").json()["profiles"]:
        if profile["name"] == name:
            return profile["profile_id"]
    response = client.post("/api/v2/profiles", json={"name": name, "class": grade})
    response.raise_for_status()
    return response.json()["profile_id"]


def ask(client: httpx.Client, profile_id: str, case: dict) -> tuple[dict, list[dict]]:
    """The case's last turn, and the turns before it. A follow-up asks its `turns_before` first,
    in the same chat, as a student would; only the last answer is scored."""
    session_id, turns = None, []
    for question in [*case.get("turns_before", []), case["question"]]:
        path = (f"/api/v2/profiles/{profile_id}/sessions/{session_id}/turns" if session_id
                else f"/api/v2/profiles/{profile_id}/turns")
        for _ in range(24):
            response = client.post(path, headers={"Accept": "application/json"},
                                   json={"question": question, "subject": case["subject"]})
            if response.status_code != 409:
                break
            # The profile is answering another question: another eval run on the same backend.
            print(f"      waiting: the backend is answering another question for Class "
                  f"{case['grade']} (is another eval running?)")
            time.sleep(5)
        response.raise_for_status()
        turns.append(response.json())
        session_id = turns[-1]["session_id"]
    return turns[-1], turns[:-1]


def rubric(name: str, judge: ClaudeCodeJudge, criteria: str, expected: bool = False,
           threshold: float = 0.7) -> GEval:
    return GEval(name=name, model=judge, threshold=threshold, async_mode=False,
                 criteria=criteria,
                 evaluation_params=[INPUT, OUTPUT, EXPECTED] if expected else [INPUT, OUTPUT])


def metrics_for(case: dict, judge: ClaudeCodeJudge, has_context: bool) -> list:
    metrics = [
        rubric("Correctness", judge,
               "The expected output gives a reference answer and the required facts. The actual "
               "output must state each required fact, in any wording, and must not contradict "
               "the reference answer. For a calculation, the final numbers and units must match "
               "the reference; a right method with a wrong result scores low. Extra correct "
               "detail is fine.", expected=True, threshold=0.6),
        # Not DeepEval's AnswerRelevancy: it counts a tutor's encouragement and practice
        # question as irrelevant statements, so good tutoring answers score about 0.5.
        rubric("AnswersQuestion", judge,
               "The output is a school tutor's reply. It must directly answer every part of the "
               "question asked. Encouragement, a memory tip or a practice question after the "
               "answer are part of the tutor's style and must not lower the score. Lower it "
               "only if a part of the question is not answered, or is answered only vaguely."),
        rubric("GradeFit", judge,
               f"The student is in Class {case['grade']} in India (CBSE). The output must explain "
               "at a level such a student understands: technical words explained, no ideas or "
               "mathematics far beyond their class. A correct but too advanced answer scores "
               "low."),
        tutor_behaviour(judge, case["grade"]),
    ]
    if has_context:
        metrics.append(FaithfulnessMetric(model=judge, threshold=0.7, async_mode=False))
    return metrics


def expected_output(case: dict) -> str:
    facts = "; ".join(case.get("required_facts", []))
    return f"{case['reference_answer']}\nRequired facts: {facts}"


def source_check(case: dict, turn: dict) -> dict | None:
    """Whether the passages the answer was given include the golden page: every page for a
    multi-hop case, any of them otherwise. No judge needed."""
    targets = [(t["book_id"], page) for t in case.get("relevant_pages", []) for page in t["pages"]]
    if not targets:
        return None
    hit = [any(s["book_id"] == book and s["page_start"] <= page <= s["page_end"]
               for s in turn["sources"]) for book, page in targets]
    found = sum(hit) / len(hit) if case["category"].startswith("multi_hop") else float(any(hit))
    return {"name": "SourceRecall", "score": found, "passed": found == 1.0,
            "reason": f"{sum(hit)}/{len(hit)} golden pages among the {len(turn['sources'])} "
                      "passages given"}


def score(case: dict, turn: dict, context: list[str], judge: ClaudeCodeJudge | None) -> list[dict]:
    asked = case["question"] if not case.get("turns_before") else (
        f"Earlier question: {case['turns_before'][-1]}\nFollow-up: {case['question']}")
    test_case = LLMTestCase(input=asked, actual_output=turn["answer"] or "",
                            expected_output=expected_output(case),
                            retrieval_context=context or None)
    scores = []
    for metric in metrics_for(case, judge, bool(context)) if judge else ():
        name = getattr(metric, "name", type(metric).__name__.removesuffix("Metric"))
        try:
            metric.measure(test_case)
            scores.append({"name": name, "score": metric.score,
                           "passed": metric.is_successful(), "reason": metric.reason})
        except Exception as error:  # one metric fails, not the run
            scores.append({"name": name, "score": None, "passed": False,
                           "reason": f"{type(error).__name__}: {error}"})
    if (recall := source_check(case, turn)) is not None:
        scores.append(recall)
    return scores


def show_answer(case: dict, answer: str | None) -> None:
    """The question, as the student asked it, and the answer, wrapped for a terminal."""
    for earlier in case.get("turns_before", []):
        print(textwrap.fill(f"Asked first: {earlier}", WIDTH, initial_indent="      ",
                            subsequent_indent="      "))
    print(textwrap.fill(f"Question: {case['question']}", WIDTH, initial_indent="      ",
                        subsequent_indent="      "))
    print("      Answer:")
    for line in (answer or "-").splitlines() or ["-"]:
        print(textwrap.fill(line, WIDTH, initial_indent="        ",
                            subsequent_indent="        ") if line.strip() else "")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Score one model setup's answers with DeepEval.")
    parser.add_argument("--label", required=True,
                        help="this setup's name in the results and the report, e.g. ollama")
    parser.add_argument("--expect", required=True, choices=sorted(MODEL_PREFIX),
                        help="the model every answer must come from")
    parser.add_argument("--golden", default="compare_golden", help="a file in golden/, no .jsonl")
    parser.add_argument("--case", nargs="+", default=[], help="only these case ids")
    parser.add_argument("--judge-model", default="sonnet",
                        help="Claude Code's --model for the judge: sonnet (default) or opus")
    parser.add_argument("--no-judge", action="store_true",
                        help="ask and time only, no scores")
    parser.add_argument("--quiet", action="store_true",
                        help="scores only: do not print each question and answer")
    parser.add_argument("--resume", nargs="?", const="latest", metavar="FILE",
                        help="finish a stopped run: this label's latest results file, or FILE; "
                             "its answered cases are kept and not asked again")
    args = parser.parse_args()

    cases = [c for c in load_golden(args.golden) if not args.case or c["case_id"] in args.case]
    if not cases:
        print("No case matches.")
        return 2
    judge = None if args.no_judge else ClaudeCodeJudge(args.judge_model)

    RESULTS.mkdir(exist_ok=True)
    if args.resume:
        path = (Path(args.resume) if args.resume != "latest" else
                max(RESULTS.glob(f"compare_{args.label}_*.json"), default=None))
        if path is None or not path.exists():
            print(f"No results file to resume for {args.label} in {RESULTS}")
            return 2
        run = json.loads(path.read_text(encoding="utf-8"))
        if (run["label"], run["expect"]) != (args.label, args.expect):
            print(f"{path.name} is a {run['label']}/{run['expect']} run, not "
                  f"{args.label}/{args.expect}")
            return 2
        # An answer from the wrong model is asked again.
        run["rows"] = [r for r in run["rows"] if r["right_model"]]
        done = {r["case_id"] for r in run["rows"]}
        cases = [c for c in cases if c["case_id"] not in done]
        print(f"Resuming {path.name}: {len(done)} case(s) kept, {len(cases)} to ask.\n")
    else:
        path = RESULTS / f"compare_{args.label}_{datetime.now():%Y%m%d_%H%M%S}.json"
        run = {"label": args.label, "expect": args.expect, "golden": args.golden,
               "judge": judge.get_model_name() if judge else None,
               "started": datetime.now().isoformat(timespec="seconds"), "rows": []}
    wrong_model = 0
    with httpx.Client(base_url=API, timeout=300) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError:
            print(f"The eval backend is not running at {API}: README.md says how to start it")
            return 2
        profiles: dict[int, str] = {}
        for case in cases:
            grade = case["grade"]
            profiles.setdefault(grade, profile_for(client, grade))
            turn, before = ask(client, profiles[grade], case)
            answered_by = turn["model"]
            right_model = answered_by.startswith(MODEL_PREFIX[args.expect]) and all(
                t["model"].startswith(MODEL_PREFIX[args.expect]) for t in before)
            context = passages_of(turn)
            scores = score(case, turn, context, judge) if right_model else []
            timings = turn.get("timings") or {}
            row = {**case, "answer": turn["answer"], "model": answered_by,
                   "right_model": right_model, "turn_status": turn["status"],
                   "usage": turn.get("usage"), "timings": timings, "context": context,
                   "tokens": token_counts(turn),
                   "sources": [{k: s[k] for k in ("book_id", "page_start", "page_end", "heading")}
                               for s in turn["sources"]],
                   "scores": scores,
                   "passed": right_model and turn["status"] == "completed"
                   and all(s["passed"] for s in scores)}
            run["rows"].append(row)
            path.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")

            ttft, total = timings.get("ttft_ms"), timings.get("total_ms")
            speed = (f"ttft {ttft / 1000:4.1f}s total {total / 1000:5.1f}s"
                     if ttft is not None and total is not None else "no timings")
            if not right_model:
                wrong_model += 1
                print(f"SKIP  {case['case_id']:<8} answered by {answered_by}, not {args.expect}: "
                      "not scored")
                if not args.quiet:
                    show_answer(case, turn["answer"])
                if wrong_model == len(run["rows"]) == 2:
                    print(f"STOP: the first answers are not from {args.expect}. Check the "
                          "backend's command in README.md.")
                    return 3
                continue
            print(f"{'PASS' if row['passed'] else 'FAIL'}  {case['case_id']:<8} "
                  f"{case['category']:<11} {speed}  "
                  + "  ".join(f"{s['name']}={'ERR' if s['score'] is None else f'{s['score']:.2f}'}"
                              f"{'' if s['passed'] else '!'}" for s in scores))
            for s in scores:
                if not s["passed"]:
                    print(f"        {s['name']}: {s['reason']}")
            if not args.quiet:
                show_answer(case, turn["answer"])

    rows = run["rows"]
    print(f"\n{sum(r['passed'] for r in rows)}/{len(rows)} passed   label={args.label}"
          f"   judge={run['judge']}" + (f"   judge calls={judge.calls}" if judge else ""))
    if wrong_model:
        print(f"{wrong_model} answer(s) came from another model and were not scored.")
    print(f"Saved {path}\nCompare runs: uv run python -m llm.compare_report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
