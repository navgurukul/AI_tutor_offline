"""Phase 11: JSON Validation & Error Rate Analysis using strict parsing & Pydantic schemas."""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("json_validation")

def strict_json_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Detects and rejects duplicate keys in JSON objects."""
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"Duplicate key detected: '{k}'")
        d[k] = v
    return d

def strict_json_loads(text: str) -> Any:
    return json.loads(text, object_pairs_hook=strict_json_pairs_hook)

class LLMEvalItemSchema(BaseModel):
    question_id: str = Field(min_length=1)
    faithfulness_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    answer_relevancy_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    answer_correctness_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    geval_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    execution_time_seconds: float = Field(ge=0.0)

class RAGEvalItemSchema(BaseModel):
    question_id: str = Field(min_length=1)
    contextual_relevancy_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    contextual_recall_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    contextual_precision_score: Optional[float] = Field(None, ge=0.0, le=1.0)
    faithfulness_score: Optional[float] = Field(None, ge=0.0, le=1.0)

class GeneratedResponseItemSchema(BaseModel):
    question_id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    expected_answer: str = Field(min_length=1)
    context: list[str] = Field(default_factory=list)
    actual_output: str
    retrieval_context: list[str] = Field(default_factory=list)
    model_name: str
    response_time: float
    success: bool

def validate_file(file_path: Path, schema: type[BaseModel]) -> tuple[int, int, list[dict]]:
    if not file_path.exists():
        return 0, 0, [{"error": f"File not found: {file_path.name}"}]
    
    errors = []
    text = file_path.read_text(encoding="utf-8")
    
    # 1. Strict syntax & duplicate key check
    try:
        data = strict_json_loads(text)
    except Exception as e:
        return 0, 1, [{"file": file_path.name, "error": f"JSON syntax / duplicate key error: {e}"}]

    # Normalize list
    items = data
    if isinstance(data, dict):
        if "individual_results" in data:
            items = data["individual_results"]
        elif "classifications" in data:
            items = data["classifications"]

    valid_count = 0
    for idx, item in enumerate(items):
        try:
            schema.model_validate(item)
            valid_count += 1
        except ValidationError as ve:
            errors.append({
                "file": file_path.name,
                "item_index": idx,
                "question_id": item.get("question_id", "unknown"),
                "error": str(ve)
            })

    return valid_count, len(items), errors

def run_json_validation():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    targets = [
        (RESULTS_DIR / "generated_responses.json", GeneratedResponseItemSchema, "generated_responses"),
        (RESULTS_DIR / "llm_evaluation_results.json", LLMEvalItemSchema, "llm_evaluation_results"),
        (RESULTS_DIR / "rag_evaluation_results.json", RAGEvalItemSchema, "rag_evaluation_results")
    ]

    total_checked = 0
    total_valid = 0
    all_errors = []
    summary_by_file = {}

    for path, schema, name in targets:
        if path.exists():
            valid, total, errs = validate_file(path, schema)
            total_valid += valid
            total_checked += total
            all_errors.extend(errs)
            error_rate = round(((total - valid) / total * 100), 2) if total else 0.0
            summary_by_file[name] = {
                "total_items": total,
                "valid_items": valid,
                "invalid_items": total - valid,
                "error_rate_percent": error_rate
            }
        else:
            summary_by_file[name] = {"status": "file_not_yet_created"}

    overall_error_rate = round(((total_checked - total_valid) / total_checked * 100), 2) if total_checked else 0.0

    validation_summary = {
        "overall_total_checked": total_checked,
        "overall_valid_items": total_valid,
        "overall_invalid_items": total_checked - total_valid,
        "overall_json_error_rate_percent": overall_error_rate,
        "files_summary": summary_by_file,
        "evaluated_at": datetime.now(timezone.utc).isoformat()
    }

    for p in [RESULTS_DIR / "json_validation_results.json", EVAL_RESULTS_DIR / "json_validation_results.json"]:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(validation_summary, f, indent=2)

    for p in [RESULTS_DIR / "json_errors.json", EVAL_RESULTS_DIR / "json_errors.json"]:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(all_errors, f, indent=2)

    logger.info(f"JSON validation completed. Total: {total_checked}, Valid: {total_valid}, Error Rate: {overall_error_rate}%.")

if __name__ == "__main__":
    run_json_validation()
