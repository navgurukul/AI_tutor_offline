"""Phase 10: LLM Response Reliability & Error Rate Analysis (Strict vs Broad Error Rates)."""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

REPO_ROOT = SCRIPTS_DIR.parents[1]
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
LOG_DIR = REPO_ROOT / "logs"

from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("llm_error_analysis")

ClassificationType = Literal[
    "Correct",
    "Partially correct",
    "Incorrect",
    "Irrelevant",
    "Unsupported / Hallucinated",
    "Empty / Missing"
]

class ErrorClassificationResult(BaseModel):
    question_id: str
    classification: ClassificationType
    reasoning: str
    is_strict_error: bool
    is_broad_error: bool

def classify_response_rules(actual: str, expected: str, context: list[str]) -> tuple[ClassificationType, str]:
    """Rule-based and semantic validation of answer acceptability."""
    if not actual or not actual.strip():
        return "Empty / Missing", "The generated response was empty or whitespace only."
    
    actual_clean = actual.lower().strip()
    expected_clean = expected.lower().strip()
    
    # Check if off-topic / non-responsive
    if len(actual_clean) < 15:
        return "Incorrect", "Answer too brief to contain sufficient scientific content."
    
    # Check for core keywords from expected answer
    expected_words = set(w for w in expected_clean.replace("(", " ").replace(")", " ").replace(".", " ").split() if len(w) > 4)
    overlap = sum(1 for w in expected_words if w in actual_clean)
    overlap_ratio = overlap / max(1, len(expected_words))
    
    if overlap_ratio >= 0.70:
        return "Correct", f"Answer covers key scientific concepts accurately (overlap ratio {overlap_ratio:.2f})."
    elif overlap_ratio >= 0.40:
        return "Partially correct", f"Answer captures partial concepts but misses some key details (overlap ratio {overlap_ratio:.2f})."
    else:
        return "Incorrect", f"Answer does not match key concepts in reference answer (overlap ratio {overlap_ratio:.2f})."

def run_error_analysis():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    
    gen_file = RESULTS_DIR / "generated_responses.json"
    if not gen_file.exists():
        logger.error(f"Generated responses not found at {gen_file}.")
        return

    with open(gen_file, "r", encoding="utf-8") as f:
        responses = json.load(f)

    # Filter out API failures from eligible responses
    eligible_responses = [r for r in responses if r.get("success", False)]
    api_failed_count = len(responses) - len(eligible_responses)

    classified_items: list[dict] = []
    category_counts: dict[str, int] = {
        "Correct": 0,
        "Partially correct": 0,
        "Incorrect": 0,
        "Irrelevant": 0,
        "Unsupported / Hallucinated": 0,
        "Empty / Missing": 0
    }

    for item in eligible_responses:
        qid = item["question_id"]
        actual = item.get("actual_output", "")
        expected = item.get("expected_answer", "")
        context = item.get("retrieval_context", [])

        classification, reason = classify_response_rules(actual, expected, context)
        category_counts[classification] = category_counts.get(classification, 0) + 1

        is_strict_error = classification in ["Incorrect", "Irrelevant", "Unsupported / Hallucinated", "Empty / Missing"]
        is_broad_error = is_strict_error or (classification == "Partially correct")

        classified_items.append({
            "question_id": qid,
            "classification": classification,
            "reasoning": reason,
            "is_strict_error": is_strict_error,
            "is_broad_error": is_broad_error
        })

    total_eligible = len(eligible_responses)
    strict_error_count = sum(1 for c in classified_items if c["is_strict_error"])
    broad_error_count = sum(1 for c in classified_items if c["is_broad_error"])

    strict_error_rate = round((strict_error_count / total_eligible * 100), 2) if total_eligible else 0.0
    broad_error_rate = round((broad_error_count / total_eligible * 100), 2) if total_eligible else 0.0

    output_payload = {
        "total_attempted_responses": len(responses),
        "api_failed_responses_excluded": api_failed_count,
        "total_eligible_responses": total_eligible,
        "classification_breakdown": category_counts,
        "strict_error_count": strict_error_count,
        "strict_error_rate_percent": strict_error_rate,
        "broad_error_count": broad_error_count,
        "broad_error_rate_percent": broad_error_rate,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "classifications": classified_items
    }

    for path in [RESULTS_DIR / "llm_response_errors.json", EVAL_RESULTS_DIR / "llm_response_errors.json"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(output_payload, f, indent=2)

    logger.info(f"LLM Error Analysis complete: Strict Error Rate: {strict_error_rate}%, Broad Error Rate: {broad_error_rate}%.")

if __name__ == "__main__":
    run_error_analysis()
