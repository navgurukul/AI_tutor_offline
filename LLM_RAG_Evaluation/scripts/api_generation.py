"""Executes API generation pipeline for Golden Dataset questions against AI Tutor API."""

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "dataset" / "golden_dataset.json"
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
LIBRARY_DB = REPO_ROOT / "backend" / "data" / "user-library.db"
LOG_DIR = REPO_ROOT / "logs"

API_BASE_URL = os.environ.get("AITUTOR_API_URL", "http://127.0.0.1:8000")
PROFILE_ID = os.environ.get("AITUTOR_PROFILE_ID", "01a1394fdb9f734ca3d4f3aaabaccad0") # Class 12 Brave Panda

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "api.log", mode="a", encoding="utf-8")
    ]
)
logger = logging.getLogger("api_generation")

def get_retrieved_passages(sources: list[dict]) -> list[str]:
    """Retrieve actual text chunks from user-library.db for citations returned in turn.sources."""
    if not sources or not LIBRARY_DB.exists():
        return []
    
    passages = []
    try:
        with sqlite3.connect(f"file:{LIBRARY_DB}?mode=ro", uri=True) as db:
            for s in sources:
                rows = db.execute(
                    """
                    SELECT text FROM chunks
                    WHERE book_id = ? AND page_start = ? AND page_end = ? AND heading = ?
                    """,
                    (s.get("book_id"), s.get("page_start"), s.get("page_end"), s.get("heading"))
                ).fetchall()
                for (text,) in rows:
                    if text and text not in passages:
                        passages.append(text)
    except Exception as e:
        logger.error(f"Error querying library DB for passages: {e}")
        
    return passages

def run_generation(limit: int | None = None, single_id: str | None = None):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    
    with open(DATASET_PATH, "r", encoding="utf-8") as f:
        dataset = json.load(f)
        
    responses_file = RESULTS_DIR / "generated_responses.json"
    existing_responses: dict[str, dict] = {}
    if responses_file.exists():
        try:
            with open(responses_file, "r", encoding="utf-8") as f:
                saved = json.load(f)
                existing_responses = {item["question_id"]: item for item in saved}
        except Exception as e:
            logger.warning(f"Could not load existing responses: {e}")

    api_errors = []
    errors_file = RESULTS_DIR / "api_errors.json"
    if errors_file.exists():
        try:
            with open(errors_file, "r", encoding="utf-8") as f:
                api_errors = json.load(f)
        except Exception:
            pass

    items_to_process = dataset
    if single_id:
        items_to_process = [item for item in dataset if item["question_id"] == single_id]
    elif limit is not None:
        items_to_process = dataset[:limit]

    logger.info(f"Starting API generation for {len(items_to_process)} questions against {API_BASE_URL} (Profile: {PROFILE_ID}).")

    turn_url = f"{API_BASE_URL}/api/v2/profiles/{PROFILE_ID}/turns"
    client = httpx.Client(timeout=180.0)

    for idx, item in enumerate(items_to_process, 1):
        qid = item["question_id"]
        if qid in existing_responses and not single_id:
            logger.info(f"[{idx}/{len(items_to_process)}] {qid} already generated. Skipping.")
            continue

        question_text = item["question"]
        expected_ans = item["expected_answer"]
        golden_context = item["relevant_chunks"]

        logger.info(f"[{idx}/{len(items_to_process)}] Sending {qid}: '{question_text[:60]}...'")

        start_time = time.perf_counter()
        http_status = None
        success = False
        error_type = None
        error_message = None
        actual_output = None
        retrieval_context = []
        model_name = None
        raw_response = None

        # Retry up to 3 times on 409 (turn in progress)
        for attempt in range(1, 4):
            try:
                resp = client.post(
                    turn_url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json={
                        "question": question_text,
                        "input_mode": "text",
                        "subject": "physics"
                    }
                )
                http_status = resp.status_code

                if resp.status_code == 409:
                    logger.warning(f"{qid}: Device busy (409 Turn In Progress). Waiting 5s before attempt {attempt+1}...")
                    time.sleep(5)
                    continue

                raw_response = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text

                if resp.is_success:
                    turn_data = raw_response if isinstance(raw_response, dict) else {}
                    actual_output = turn_data.get("answer")
                    model_name = turn_data.get("model")
                    sources = turn_data.get("sources", [])
                    retrieval_context = get_retrieved_passages(sources)
                    success = True
                    break
                else:
                    error_type = f"HTTP_{resp.status_code}"
                    error_message = f"API error {resp.status_code}: {resp.text[:200]}"
                    break

            except httpx.TimeoutException as e:
                error_type = "TIMEOUT"
                error_message = str(e)
                logger.error(f"{qid} timed out: {e}")
                break
            except httpx.ConnectError as e:
                error_type = "CONNECTION_ERROR"
                error_message = str(e)
                logger.error(f"{qid} connection error: {e}")
                break
            except Exception as e:
                error_type = "UNEXPECTED_ERROR"
                error_message = str(e)
                logger.error(f"{qid} error: {e}")
                break

        elapsed_time = round(time.perf_counter() - start_time, 3)

        if not success:
            api_errors.append({
                "question_id": qid,
                "endpoint": turn_url,
                "http_status": http_status,
                "error_category": error_type,
                "error_message": error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "attempt_number": attempt
            })

        record = {
            "question_id": qid,
            "question": question_text,
            "expected_answer": expected_ans,
            "context": golden_context, # Reference passages from PDF
            "actual_output": actual_output or "",
            "retrieval_context": retrieval_context, # Actual chunks from RAG DB
            "model_name": model_name or "unknown",
            "response_time": elapsed_time,
            "http_status_code": http_status,
            "success": success,
            "error_type": error_type,
            "error_message": error_message,
            "raw_api_response": raw_response
        }

        existing_responses[qid] = record

        # Save checkpoint incrementally
        response_list = [existing_responses[k] for k in sorted(existing_responses.keys())]
        for path in [RESULTS_DIR / "generated_responses.json", EVAL_RESULTS_DIR / "generated_responses.json"]:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(response_list, f, indent=2)

        # Update errors
        for path in [RESULTS_DIR / "api_errors.json", EVAL_RESULTS_DIR / "api_errors.json"]:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(api_errors, f, indent=2)

        # Brief rate-limiting pause
        time.sleep(1)

    # Compute and save API reliability metrics
    total_requests = len(existing_responses)
    failed_requests = sum(1 for r in existing_responses.values() if not r["success"])
    success_requests = total_requests - failed_requests
    error_rate = round((failed_requests / total_requests * 100), 2) if total_requests else 0.0
    success_rate = round((success_requests / total_requests * 100), 2) if total_requests else 0.0

    error_cats = {}
    for err in api_errors:
        cat = err.get("error_category", "UNKNOWN")
        error_cats[cat] = error_cats.get(cat, 0) + 1

    reliability_summary = {
        "total_api_requests": total_requests,
        "successful_api_requests": success_requests,
        "failed_api_requests": failed_requests,
        "api_success_rate_percent": success_rate,
        "api_error_rate_percent": error_rate,
        "http_error_categorization": error_cats,
        "evaluated_at": datetime.now(timezone.utc).isoformat()
    }

    for path in [RESULTS_DIR / "api_reliability.json", EVAL_RESULTS_DIR / "api_reliability.json"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(reliability_summary, f, indent=2)

    logger.info(f"API generation complete. Total: {total_requests}, Success: {success_requests}, Failed: {failed_requests} ({error_rate}% error rate).")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run API generation for evaluation")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of questions to process")
    parser.add_argument("--case", type=str, default=None, help="Process single question ID (e.g. Q001)")
    args = parser.parse_args()

    run_generation(limit=args.limit, single_id=args.case)
