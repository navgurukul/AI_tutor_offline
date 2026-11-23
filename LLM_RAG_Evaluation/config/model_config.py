"""Centralized Model and Evaluation Configuration.

Allows seamless switching of generation models while strictly preserving
the judge model (gemma4:12b) and evaluation thresholds.
"""

import os
from pathlib import Path
from typing import Any, Dict

# Repository paths
CONFIG_DIR = Path(__file__).resolve().parent
REPO_ROOT = CONFIG_DIR.parents[1]
DATASET_PATH = REPO_ROOT / "dataset" / "golden_dataset.json"
DATASET_BACKUP_PATH = REPO_ROOT / "dataset" / "backups" / "golden_dataset_150_backup.json"
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
REPORTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "reports"

# ---------------------------------------------------------------------------
# Centralized Model Settings (Environment variable overrides supported)
# ---------------------------------------------------------------------------
DEFAULT_GENERATION_MODEL = "gemma4:e2b"
DEFAULT_JUDGE_MODEL = "gemma4:12b"
DEFAULT_ACADEMIC_THRESHOLD = 0.70

GENERATION_MODEL: str = os.environ.get("AITUTOR_GENERATION_MODEL", DEFAULT_GENERATION_MODEL)
JUDGE_MODEL: str = os.environ.get("AITUTOR_JUDGE_MODEL", DEFAULT_JUDGE_MODEL)
ACADEMIC_THRESHOLD: float = float(os.environ.get("AITUTOR_EVAL_THRESHOLD", str(DEFAULT_ACADEMIC_THRESHOLD)))

# API settings
API_BASE_URL: str = os.environ.get("AITUTOR_API_URL", "http://127.0.0.1:8000")
PROFILE_ID: str = os.environ.get("AITUTOR_PROFILE_ID", "01a1394fdb9f734ca3d4f3aaabaccad0")
OLLAMA_BASE_URL: str = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


def get_generation_model() -> str:
    """Return the active generation model name."""
    return os.environ.get("AITUTOR_GENERATION_MODEL", GENERATION_MODEL)


def get_judge_model() -> str:
    """Return the active judge model name (must remain gemma4:12b)."""
    return os.environ.get("AITUTOR_JUDGE_MODEL", JUDGE_MODEL)


def get_academic_threshold() -> float:
    """Return the academic passing threshold (0.70 standard)."""
    return float(os.environ.get("AITUTOR_EVAL_THRESHOLD", str(ACADEMIC_THRESHOLD)))


def get_evaluation_meta(additional: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Return standardized metadata to be included in every evaluation output."""
    meta = {
        "generation_model": get_generation_model(),
        "judge_model": get_judge_model(),
        "academic_threshold": get_academic_threshold(),
        "api_base_url": API_BASE_URL,
        "profile_id": PROFILE_ID,
    }
    if additional:
        meta.update(additional)
    return meta
