"""Configuration package for LLM RAG Evaluation."""
from .model_config import (
    ACADEMIC_THRESHOLD,
    DATASET_BACKUP_PATH,
    DATASET_PATH,
    EVAL_RESULTS_DIR,
    GENERATION_MODEL,
    JUDGE_MODEL,
    REPORTS_DIR,
    RESULTS_DIR,
    get_academic_threshold,
    get_evaluation_meta,
    get_generation_model,
    get_judge_model,
)

__all__ = [
    "GENERATION_MODEL",
    "JUDGE_MODEL",
    "ACADEMIC_THRESHOLD",
    "DATASET_PATH",
    "DATASET_BACKUP_PATH",
    "RESULTS_DIR",
    "EVAL_RESULTS_DIR",
    "REPORTS_DIR",
    "get_generation_model",
    "get_judge_model",
    "get_academic_threshold",
    "get_evaluation_meta",
]
