#!/usr/bin/env python3
"""Calculate latency, throughput, and performance metrics for Gemma 4:e2b.

Outputs results to LLM_RAG_Evaluation/results/gemma4_e2b_performance_summary.json.
"""

import argparse
import json
import logging
import math
import os
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
LOG_DIR = REPO_ROOT / "logs"

# Centralized config
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config.model_config import get_generation_model, get_evaluation_meta

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ]
)
logger = logging.getLogger("gemma4_e2b_performance")


def percentile(data: List[float], p: float) -> float:
    """Compute percentile using linear interpolation."""
    if not data:
        return 0.0
    sorted_data = sorted(data)
    k = (len(sorted_data) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_data[int(k)]
    d0 = sorted_data[int(f)] * (c - k)
    d1 = sorted_data[int(c)] * (k - f)
    return round(d0 + d1, 4)


def compute_performance():
    resp_file = RESULTS_DIR / "gemma4_e2b_generated_responses.json"
    if not resp_file.exists():
        logger.error(f"Responses file {resp_file} does not exist.")
        sys.exit(1)

    with open(resp_file, "r", encoding="utf-8") as f:
        responses = json.load(f)

    logger.info(f"Loaded {len(responses)} responses for performance calculation.")

    latencies = [r["response_time"] for r in responses if r.get("response_time") is not None and r["response_time"] > 0]
    successful = sum(1 for r in responses if r.get("success", False))
    total = len(responses)

    if not latencies:
        logger.error("No valid latency data found.")
        sys.exit(1)

    mean_lat = round(statistics.mean(latencies), 4)
    median_lat = round(statistics.median(latencies), 4)
    stdev_lat = round(statistics.stdev(latencies), 4) if len(latencies) > 1 else 0.0
    min_lat = round(min(latencies), 4)
    max_lat = round(max(latencies), 4)

    p50 = percentile(latencies, 50)
    p90 = percentile(latencies, 90)
    p95 = percentile(latencies, 95)
    p99 = percentile(latencies, 99)

    total_time = sum(latencies)
    throughput_qps = round(len(latencies) / total_time, 4) if total_time > 0 else 0.0

    # Chapter-wise breakdown
    by_chapter: Dict[str, List[float]] = {}
    for r in responses:
        ch = r.get("chapter", "Unknown")
        lat = r.get("response_time")
        if lat is not None and lat > 0:
            by_chapter.setdefault(ch, []).append(lat)

    chapter_summary = {}
    for ch, lats in sorted(by_chapter.items()):
        chapter_summary[ch] = {
            "count": len(lats),
            "mean_seconds": round(statistics.mean(lats), 4),
            "median_seconds": round(statistics.median(lats), 4),
            "p95_seconds": percentile(lats, 95),
            "min_seconds": round(min(lats), 4),
            "max_seconds": round(max(lats), 4)
        }

    summary = {
        "metadata": get_evaluation_meta({
            "model_evaluated": get_generation_model(),
        }),
        "sample_size": total,
        "successful_requests": successful,
        "failed_requests": total - successful,
        "success_rate_percent": round(successful / total * 100, 2) if total else 0.0,
        "latency_metrics_seconds": {
            "mean": mean_lat,
            "median": median_lat,
            "std_dev": stdev_lat,
            "min": min_lat,
            "max": max_lat,
            "p50": p50,
            "p90": p90,
            "p95": p95,
            "p99": p99,
        },
        "throughput": {
            "total_execution_time_seconds": round(total_time, 2),
            "queries_per_second": throughput_qps,
        },
        "chapter_breakdown": chapter_summary,
        "calculated_at": datetime.now(timezone.utc).isoformat()
    }

    out_file = RESULTS_DIR / "gemma4_e2b_performance_summary.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    logger.info(f"Performance summary saved to {out_file.name}: Mean={mean_lat}s, P50={p50}s, P95={p95}s, QPS={throughput_qps}")


if __name__ == "__main__":
    compute_performance()
