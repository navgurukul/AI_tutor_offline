"""Phase 9: DeepEval RAG Evaluation (Contextual Relevancy, Contextual Recall, Contextual Precision, Faithfulness)."""

import argparse
import json
import logging
import os
import statistics
import sys
import time

os.environ["DEEPEVAL_PER_ATTEMPT_TIMEOUT_SECONDS_OVERRIDE"] = "600"
os.environ["DEEPEVAL_MAX_RETRIES"] = "2"
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

REPO_ROOT = SCRIPTS_DIR.parents[1]
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
LOG_DIR = REPO_ROOT / "logs"

from deepeval.metrics import (
    ContextualPrecisionMetric,
    ContextualRecallMetric,
    ContextualRelevancyMetric,
    FaithfulnessMetric,
)
from deepeval.test_case import LLMTestCase
from ollama_judge import OllamaJudge

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "evaluation.log", mode="a", encoding="utf-8")
    ]
)
logger = logging.getLogger("rag_evaluation")

def run_rag_evaluation(judge_model: str = "gemma4:12b", limit: int | None = None, case_id: str | None = None):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    gen_file = RESULTS_DIR / "generated_responses.json"
    if not gen_file.exists():
        logger.error(f"Generated responses not found at {gen_file}. Run api_generation.py first.")
        return

    with open(gen_file, "r", encoding="utf-8") as f:
        responses = json.load(f)

    output_file = RESULTS_DIR / "rag_evaluation_results.json"
    existing_evals: dict[str, dict] = {}
    if output_file.exists():
        try:
            with open(output_file, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict) and "individual_results" in saved:
                    existing_evals = {r["question_id"]: r for r in saved["individual_results"]}
        except Exception:
            pass

    judge = OllamaJudge(model_name=judge_model)
    logger.info(f"Initialized RAG evaluator with judge {judge_model}.")

    items = responses
    if case_id:
        items = [r for r in responses if r["question_id"] == case_id]
    elif limit is not None:
        items = responses[:limit]

    logger.info(f"Evaluating {len(items)} cases for RAG metrics...")

    for idx, item in enumerate(items, 1):
        qid = item["question_id"]
        if qid in existing_evals and not case_id:
            logger.info(f"[{idx}/{len(items)}] {qid} already evaluated for RAG. Skipping.")
            continue

        question = item["question"]
        actual_output = item["actual_output"]
        expected_output = item["expected_answer"]
        golden_context = item["context"] # Reference chunks
        actual_retrieval_context = (item.get("retrieval_context") or ["No relevant passages retrieved."])[:3]

        logger.info(f"[{idx}/{len(items)}] RAG Evaluation for {qid}...")
        start_eval = time.perf_counter()

        test_case = LLMTestCase(
            input=question,
            actual_output=actual_output,
            expected_output=expected_output,
            context=golden_context,
            retrieval_context=actual_retrieval_context
        )

        res: dict[str, Any] = {
            "question_id": qid,
            "contextual_relevancy_score": None,
            "contextual_relevancy_reason": None,
            "contextual_recall_score": None,
            "contextual_recall_reason": None,
            "contextual_precision_score": None,
            "contextual_precision_reason": None,
            "faithfulness_score": None,
            "faithfulness_reason": None,
            "retrieved_chunk_count": len(item["retrieval_context"]),
            "retrieval_empty": len(item["retrieval_context"]) == 0,
            "execution_time_seconds": 0.0,
            "evaluation_errors": []
        }

        # 1. Contextual Relevancy (Do retrieved chunks answer the query without irrelevant text?)
        try:
            c_rel_metric = ContextualRelevancyMetric(model=judge, threshold=0.7, async_mode=False)
            c_rel_metric.measure(test_case)
            res["contextual_relevancy_score"] = round(float(c_rel_metric.score), 4)
            res["contextual_relevancy_reason"] = c_rel_metric.reason
        except Exception as e:
            res["evaluation_errors"].append(f"ContextualRelevancyMetric error: {e}")
            logger.warning(f"{qid} ContextualRelevancy failed: {e}")

        # 2. Contextual Recall (Do retrieved chunks align with the expected golden information?)
        try:
            c_rec_metric = ContextualRecallMetric(model=judge, threshold=0.7, async_mode=False)
            c_rec_metric.measure(test_case)
            res["contextual_recall_score"] = round(float(c_rec_metric.score), 4)
            res["contextual_recall_reason"] = c_rec_metric.reason
        except Exception as e:
            res["evaluation_errors"].append(f"ContextualRecallMetric error: {e}")
            logger.warning(f"{qid} ContextualRecall failed: {e}")

        # 3. Contextual Precision (Are relevant chunks ranked higher than irrelevant ones?)
        try:
            c_prec_metric = ContextualPrecisionMetric(model=judge, threshold=0.7, async_mode=False)
            c_prec_metric.measure(test_case)
            res["contextual_precision_score"] = round(float(c_prec_metric.score), 4)
            res["contextual_precision_reason"] = c_prec_metric.reason
        except Exception as e:
            res["evaluation_errors"].append(f"ContextualPrecisionMetric error: {e}")
            logger.warning(f"{qid} ContextualPrecision failed: {e}")

        # 4. Faithfulness (Is the answer grounded strictly in retrieved context?)
        try:
            faith_metric = FaithfulnessMetric(model=judge, threshold=0.7, async_mode=False)
            faith_metric.measure(test_case)
            res["faithfulness_score"] = round(float(faith_metric.score), 4)
            res["faithfulness_reason"] = faith_metric.reason
        except Exception as e:
            res["evaluation_errors"].append(f"FaithfulnessMetric error: {e}")
            logger.warning(f"{qid} Faithfulness failed: {e}")

        res["execution_time_seconds"] = round(time.perf_counter() - start_eval, 3)
        existing_evals[qid] = res

        save_rag_results(existing_evals, judge_model)

    logger.info("RAG Evaluation completed.")

def compute_metric_stats(scores: list[float]) -> dict:
    if not scores:
        return {"count": 0, "mean": None, "median": None, "min": None, "max": None}
    return {
        "count": len(scores),
        "mean": round(statistics.mean(scores), 4),
        "median": round(statistics.median(scores), 4),
        "min": round(min(scores), 4),
        "max": round(max(scores), 4)
    }

def save_rag_results(evals_dict: dict[str, dict], judge_model: str):
    eval_list = [evals_dict[k] for k in sorted(evals_dict.keys())]

    c_rel_scores = [r["contextual_relevancy_score"] for r in eval_list if r["contextual_relevancy_score"] is not None]
    c_rec_scores = [r["contextual_recall_score"] for r in eval_list if r["contextual_recall_score"] is not None]
    c_prec_scores = [r["contextual_precision_score"] for r in eval_list if r["contextual_precision_score"] is not None]
    faith_scores = [r["faithfulness_score"] for r in eval_list if r["faithfulness_score"] is not None]

    retrieval_failures = sum(1 for r in eval_list if r["retrieval_empty"])
    eval_failures = sum(1 for r in eval_list if r["evaluation_errors"])

    summary = {
        "judge_model": judge_model,
        "total_evaluated": len(eval_list),
        "retrieval_failures_count": retrieval_failures,
        "eval_failures_count": eval_failures,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "metrics_summary": {
            "contextual_relevancy": compute_metric_stats(c_rel_scores),
            "contextual_recall": compute_metric_stats(c_rec_scores),
            "contextual_precision": compute_metric_stats(c_prec_scores),
            "faithfulness": compute_metric_stats(faith_scores)
        },
        "individual_results": eval_list
    }

    for path in [RESULTS_DIR / "rag_evaluation_results.json", EVAL_RESULTS_DIR / "rag_evaluation_results.json"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run DeepEval RAG evaluation")
    parser.add_argument("--judge", type=str, default="gemma4:12b", help="Ollama judge model")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of evaluations")
    parser.add_argument("--case", type=str, default=None, help="Evaluate single question ID")
    args = parser.parse_args()

    run_rag_evaluation(judge_model=args.judge, limit=args.limit, case_id=args.case)
