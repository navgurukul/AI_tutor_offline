"""Puts compare_models runs side by side: each metric's mean and the answer times per run, then
every case, then (with --answers) each answer and the judge's reasons.

    uv run python -m llm.compare_report                          the latest run of every label
    uv run python -m llm.compare_report --labels ollama deepseek-v1
    uv run python -m llm.compare_report --answers --case NUM-003
    uv run python -m llm.compare_report results/compare_ollama_20261116_101500.json ...
"""

import argparse
import json
import statistics
import textwrap
from pathlib import Path

from common import RESULTS

METRICS = ["Correctness", "AnswersQuestion", "GradeFit", "Faithfulness", "SourceRecall",
           "TutorBehaviour"]
SHORT = {"Correctness": "Corr", "AnswersQuestion": "Ans", "GradeFit": "Grade",
         "Faithfulness": "Faith", "SourceRecall": "Src", "TutorBehaviour": "Tutor"}
WIDTH = 100


def latest_runs(labels: list[str] | None) -> list[dict]:
    newest: dict[str, Path] = {}
    for path in sorted(RESULTS.glob("compare_*.json")):  # names end in a sortable timestamp
        label = json.loads(path.read_text(encoding="utf-8"))["label"]
        newest[label] = path
    wanted = labels or sorted(newest)
    missing = [label for label in wanted if label not in newest]
    if missing:
        raise SystemExit(f"No run for {missing} in {RESULTS}")
    return [load(newest[label]) for label in wanted]


def load(path: Path) -> dict:
    run = json.loads(path.read_text(encoding="utf-8"))
    run["path"] = path
    return run


def value(row: dict, name: str) -> float | None:
    return next((s["score"] for s in row["scores"] if s["name"] == name), None)


def seconds(rows: list[dict], key: str) -> list[float]:
    return [r["timings"][key] / 1000 for r in rows
            if r.get("right_model") and (r.get("timings") or {}).get(key) is not None]


def mean_tokens(rows: list[dict], key: str) -> str:
    """The mean of a token count over the rows that have it (runs before it was kept: -)."""
    found = [t[key] for r in rows if isinstance(t := r.get("tokens") or {}, dict)
             and isinstance(t.get(key), int)]
    return f"{statistics.mean(found):.0f}" if found else "-"


def summary(runs: list[dict]) -> None:
    print(f"{'run':<16} {'pass':>6} " + " ".join(f"{SHORT[m]:>5}" for m in METRICS)
          + f" {'TTFT med':>9} {'TTFT max':>9} {'total med':>10} {'words':>6}"
          + f" {'in tok':>7} {'cached':>7} {'out tok':>7}")
    for run in runs:
        rows = [r for r in run["rows"] if r["right_model"]]
        cells = []
        for name in METRICS:
            scores = [v for r in rows if (v := value(r, name)) is not None]
            cells.append(f"{statistics.mean(scores):5.2f}" if scores else "    -")
        ttft, total = seconds(rows, "ttft_ms"), seconds(rows, "total_ms")
        words = [len((r["answer"] or "").split()) for r in rows]
        print(f"{run['label']:<16} {sum(r['passed'] for r in rows):>2}/{len(rows):<3} "
              + " ".join(cells)
              + (f" {statistics.median(ttft):8.1f}s {max(ttft):8.1f}s {statistics.median(total):9.1f}s"
                 if ttft and total else f" {'-':>9} {'-':>9} {'-':>10}")
              + f" {statistics.mean(words) if words else 0:6.0f}"
              + "".join(f" {mean_tokens(rows, key):>7}" for key in
                        ("prompt_tokens", "cached_prompt_tokens", "completion_tokens")))
        skipped = len(run["rows"]) - len(rows)
        if skipped:
            print(f"{'':<16} {skipped} answer(s) from another model, left out")
    print(f"\nJudge: {', '.join(sorted({str(r['judge']) for r in runs}))}. TTFT is the backend's time to "
          "the first word. A score is 0-1.\n")


def per_case(runs: list[dict]) -> None:
    ids = list(dict.fromkeys(r["case_id"] for run in runs for r in run["rows"]))
    header = f"{'case':<9} {'type':<11}" + "".join(
        f" | {run['label'][:14]:<14} {'Corr':>4} {'TTFT':>5}" for run in runs)
    print(header)
    print("-" * len(header))
    for case_id in ids:
        cells, category = [], ""
        for run in runs:
            row = next((r for r in run["rows"] if r["case_id"] == case_id), None)
            if row is None:
                cells.append(f" | {'not asked':<14} {'':>4} {'':>5}")
                continue
            category = row["category"]
            if not row["right_model"]:
                cells.append(f" | {'other model':<14} {'':>4} {'':>5}")
                continue
            corr = value(row, "Correctness")
            ttft = (row.get("timings") or {}).get("ttft_ms")
            cells.append(f" | {'PASS' if row['passed'] else 'FAIL':<14} "
                         f"{'-' if corr is None else f'{corr:.2f}':>4} "
                         f"{'-' if ttft is None else f'{ttft / 1000:.1f}s':>5}")
        print(f"{case_id:<9} {category:<11}" + "".join(cells))
    print()


def answers(runs: list[dict], only: list[str]) -> None:
    ids = list(dict.fromkeys(r["case_id"] for run in runs for r in run["rows"]))
    for case_id in ids:
        if only and case_id not in only:
            continue
        first = next(r for run in runs for r in run["rows"] if r["case_id"] == case_id)
        print("=" * WIDTH)
        print(f"{case_id}  {first['category']}  Class {first['grade']}")
        print(textwrap.fill(f"Question: {first['question']}", WIDTH))
        print(textwrap.fill(f"Reference: {first['reference_answer']}", WIDTH))
        for run in runs:
            row = next((r for r in run["rows"] if r["case_id"] == case_id), None)
            if row is None:
                continue
            print(f"\n--- {run['label']} ({row['model']})")
            for line in (row["answer"] or "-").splitlines():
                print(textwrap.fill(line, WIDTH, initial_indent="  ", subsequent_indent="  "))
            for s in row["scores"]:
                mark = "ok  " if s["passed"] else "FAIL"
                shown = "ERR" if s["score"] is None else f"{s['score']:.2f}"
                print(f"  {mark} {s['name']:<16} {shown}  "
                      + textwrap.shorten(s["reason"] or "", WIDTH - 30))
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare compare_models runs.")
    parser.add_argument("files", nargs="*", type=Path, help="result files (default: latest per label)")
    parser.add_argument("--labels", nargs="+", help="these labels' latest runs, in this order")
    parser.add_argument("--answers", action="store_true", help="also print every answer")
    parser.add_argument("--case", nargs="+", default=[], help="with --answers: only these cases")
    args = parser.parse_args()
    runs = [load(path) for path in args.files] if args.files else latest_runs(args.labels)
    for run in runs:
        print(f"{run['label']}: {run['path'].name}")
    print()
    summary(runs)
    per_case(runs)
    if args.answers:
        answers(runs, args.case)


if __name__ == "__main__":
    main()
