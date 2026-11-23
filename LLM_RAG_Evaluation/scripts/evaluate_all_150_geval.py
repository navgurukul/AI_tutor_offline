#!/usr/bin/env python3
"""Run DeepEval GEval for all 150 questions in the evaluation dataset.

Evaluates every question using gemma4:12b via OllamaJudge.
Saves individual score, evaluation reason, and execution time for each question.
Never silently skips questions or fabricates scores.
Checkpoints after every question to preserve progress.
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

# Ensure repository paths are in sys.path
REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "scripts"
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
LOG_DIR = REPO_ROOT / "logs"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "geval_150_evaluation.log", mode="a", encoding="utf-8")
    ]
)
logger = logging.getLogger("evaluate_all_150_geval")

from deepeval.test_case import LLMTestCase, SingleTurnParams
from deepeval.metrics import GEval
from ollama_judge import OllamaJudge


def compute_metric_stats(scores: List[float]) -> Dict[str, Any]:
    if not scores:
        return {"count": 0, "mean": None, "median": None, "min": None, "max": None}
    import statistics
    return {
        "count": len(scores),
        "mean": round(statistics.mean(scores), 4),
        "median": round(statistics.median(scores), 4),
        "min": round(min(scores), 4),
        "max": round(max(scores), 4)
    }


def save_checkpoint(eval_dict: Dict[str, Dict[str, Any]], judge_model: str):
    eval_list = [eval_dict[k] for k in sorted(eval_dict.keys())]
    geval_scores = [r["geval_score"] for r in eval_list if r["geval_score"] is not None]
    failed_eval_count = sum(1 for r in eval_list if r.get("evaluation_errors"))

    summary = {
        "judge_model": judge_model,
        "total_evaluated": len(eval_list),
        "failed_evaluations_count": failed_eval_count,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "metrics_summary": {
            "faithfulness": {"count": 0, "mean": None, "median": None, "min": None, "max": None},
            "answer_relevancy": {"count": 0, "mean": None, "median": None, "min": None, "max": None},
            "answer_correctness": {"count": 0, "mean": None, "median": None, "min": None, "max": None},
            "geval": compute_metric_stats(geval_scores)
        },
        "individual_results": eval_list
    }

    for path in [RESULTS_DIR / "llm_evaluation_results.json", EVAL_RESULTS_DIR / "llm_evaluation_results.json"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)


def main():
    parser = argparse.ArgumentParser(description="Evaluate all 150 questions with DeepEval GEval")
    parser.add_argument("--judge", type=str, default="gemma4:12b", help="Ollama judge model")
    parser.add_argument("--start", type=int, default=0, help="Start index (0-based)")
    parser.add_argument("--limit", type=int, default=None, help="Max questions to evaluate")
    parser.add_argument("--force", action="store_true", help="Force re-evaluation of already evaluated cases")
    args = parser.parse_args()

    gen_file = RESULTS_DIR / "generated_responses.json"
    if not gen_file.exists():
        logger.error(f"Generated responses file not found at {gen_file}")
        sys.exit(1)

    with open(gen_file, "r", encoding="utf-8") as f:
        responses = json.load(f)

    logger.info(f"Loaded {len(responses)} total questions from {gen_file}.")

    # Load existing evaluations for checkpoint resume
    eval_dict: Dict[str, Dict[str, Any]] = {}
    out_file = RESULTS_DIR / "llm_evaluation_results.json"
    if out_file.exists() and not args.force:
        try:
            with open(out_file, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict) and "individual_results" in saved:
                    for r in saved["individual_results"]:
                        # Only keep entries that have a valid score and non-empty reason
                        if r.get("geval_score") is not None and r.get("geval_reason"):
                            eval_dict[r["question_id"]] = r
            logger.info(f"Loaded {len(eval_dict)} existing valid evaluations for resume.")
        except Exception as e:
            logger.warning(f"Could not load existing evaluations: {e}")

    judge = OllamaJudge(model_name=args.judge)
    logger.info(f"Initialized OllamaJudge with model: {args.judge}")

    target_responses = responses[args.start:]
    if args.limit is not None:
        target_responses = target_responses[:args.limit]

    logger.info(f"Starting evaluation of {len(target_responses)} questions (start={args.start})...")

    evaluation_steps = [
        "Check for scientific and factual accuracy against the expected answer.",
        "Verify relevant laws, principles, or formulas are accurately explained.",
        "Ensure absence of severe physical misconceptions or ungrounded claims."
    ]

    for idx, item in enumerate(target_responses, 1):
        qid = item["question_id"]

        if qid in eval_dict and not args.force:
            existing = eval_dict[qid]
            logger.info(f"[{idx}/{len(target_responses)}] {qid} already evaluated (Score: {existing.get('geval_score')}). Skipping.")
            continue

        question = item.get("question", "")
        actual = item.get("actual_output", "")
        expected = item.get("expected_answer", "")
        raw_chunks = item.get("retrieval_context") or ["No context retrieved."]
        chunks = [c[:800] for c in raw_chunks[:2]]

        test_case = LLMTestCase(
            input=question,
            actual_output=actual,
            expected_output=expected,
            retrieval_context=chunks
        )

        res: Dict[str, Any] = {
            "question_id": qid,
            "faithfulness_score": None,
            "faithfulness_reason": None,
            "answer_relevancy_score": None,
            "answer_relevancy_reason": None,
            "answer_correctness_score": None,
            "answer_correctness_reason": None,
            "geval_score": None,
            "geval_reason": None,
            "execution_time_seconds": 0.0,
            "evaluation_errors": []
        }

        t0 = time.perf_counter()
        logger.info(f"[{idx}/{len(target_responses)}] Evaluating {qid}: {question[:60]}...")

        try:
            metric = GEval(
                name="Scientific Correctness",
                criteria="Evaluate factual correctness and completeness against NCERT Class 12 Physics criteria.",
                evaluation_steps=evaluation_steps,
                evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.EXPECTED_OUTPUT],
                model=judge,
                threshold=0.70,
                async_mode=False
            )
            metric.measure(test_case)
            res["geval_score"] = round(float(metric.score), 4)
            res["geval_reason"] = metric.reason
            duration = round(time.perf_counter() - t0, 2)
            res["execution_time_seconds"] = duration
            logger.info(f"[{idx}/{len(target_responses)}] ✅ {qid}: Score={res['geval_score']} ({duration}s)")
        except Exception as e:
            duration = round(time.perf_counter() - t0, 2)
            res["execution_time_seconds"] = duration
            err_msg = f"GEval error on {qid}: {e}"
            res["evaluation_errors"].append(err_msg)
            logger.error(f"[{idx}/{len(target_responses)}] ❌ {qid} failed: {err_msg} ({duration}s)")

        eval_dict[qid] = res
        save_checkpoint(eval_dict, args.judge)

    logger.info(f"Evaluation complete. Total evaluated in checkpoint: {len(eval_dict)}/150.")


if __name__ == "__main__":
    main()
