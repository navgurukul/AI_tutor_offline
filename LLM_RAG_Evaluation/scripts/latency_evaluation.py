"""Phase 12: High-Resolution Latency, TTFT, and Throughput Performance Benchmarking."""

import argparse
import csv
import json
import logging
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "results"
EVAL_RESULTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "results"
DATASET_PATH = REPO_ROOT / "dataset" / "golden_dataset.json"

API_BASE_URL = "http://127.0.0.1:8000"
PROFILE_ID = "01a1394fdb9f734ca3d4f3aaabaccad0" # Class 12 Brave Panda

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("latency_evaluation")

def parse_sse_stream(response_iterator):
    """Parses SSE stream lines into event types and data payloads."""
    current_event = None
    for line in response_iterator:
        line = line.strip()
        if not line:
            continue
        if line.startswith("event:"):
            current_event = line[len("event:"):].strip()
        elif line.startswith("data:") and current_event:
            data_str = line[len("data:"):].strip()
            yield current_event, data_str
            current_event = None

def run_performance_benchmark(sample_size: int = 15):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    with open(DATASET_PATH, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    test_questions = dataset[:sample_size]
    turn_url = f"{API_BASE_URL}/api/v2/profiles/{PROFILE_ID}/turns"
    client = httpx.Client(timeout=180.0)

    # 1. Warm-up Request
    logger.info("Executing warm-up request...")
    warmup_start = time.perf_counter()
    cold_start_latency = None
    try:
        resp = client.post(
            turn_url,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            json={"question": "What is electric charge?", "input_mode": "text", "subject": "physics"}
        )
        cold_start_latency = round(time.perf_counter() - warmup_start, 3)
        logger.info(f"Warm-up completed in {cold_start_latency}s (Status: {resp.status_code}).")
    except Exception as e:
        logger.warning(f"Warm-up failed: {e}")

    # 2. Benchmark runs measuring TTFT and Throughput via SSE streaming
    csv_rows = []
    total_latencies = []
    ttft_values = []
    throughputs = []
    timeouts = 0

    logger.info(f"Starting performance benchmarks across {len(test_questions)} sample questions...")

    for idx, item in enumerate(test_questions, 1):
        qid = item["question_id"]
        q_text = item["question"]
        logger.info(f"[{idx}/{len(test_questions)}] Benchmarking {qid}...")

        req_start = time.perf_counter()
        first_token_time = None
        stream_end_time = None
        server_ttft_ms = None
        server_total_ms = None
        completion_tokens = 0
        answer_text = ""
        status_code = None

        try:
            with client.stream(
                "POST",
                turn_url,
                headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
                json={"question": q_text, "input_mode": "text", "subject": "physics"}
            ) as response:
                status_code = response.status_code
                for event, data_str in parse_sse_stream(response.iter_lines()):
                    if event == "answer.delta":
                        if first_token_time is None:
                            first_token_time = time.perf_counter()
                        try:
                            delta = json.loads(data_str)
                            answer_text += delta.get("text", "")
                        except Exception:
                            pass
                    elif event == "answer.completed":
                        stream_end_time = time.perf_counter()
                        try:
                            completed_data = json.loads(data_str)
                            timings = completed_data.get("timings", {})
                            usage = completed_data.get("usage", {})
                            server_ttft_ms = timings.get("ttft_ms")
                            server_total_ms = timings.get("total_ms")
                            completion_tokens = usage.get("completion_tokens", 0)
                        except Exception:
                            pass

        except httpx.TimeoutException:
            timeouts += 1
            logger.warning(f"{qid} timed out")
            continue
        except Exception as e:
            logger.error(f"{qid} error: {e}")
            continue

        if stream_end_time is None:
            stream_end_time = time.perf_counter()

        client_total_s = round(stream_end_time - req_start, 3)
        client_ttft_s = round(first_token_time - req_start, 3) if first_token_time else None
        
        # Calculate throughput (tokens/sec)
        generation_time_s = (stream_end_time - first_token_time) if (first_token_time and stream_end_time > first_token_time) else client_total_s
        tokens_per_sec = round(completion_tokens / max(0.001, generation_time_s), 2) if completion_tokens > 0 else 0.0

        total_latencies.append(client_total_s)
        if client_ttft_s is not None:
            ttft_values.append(client_ttft_s)
        if tokens_per_sec > 0:
            throughputs.append(tokens_per_sec)

        csv_rows.append({
            "question_id": qid,
            "status_code": status_code,
            "total_latency_seconds": client_total_s,
            "client_ttft_seconds": client_ttft_s,
            "server_ttft_ms": server_ttft_ms,
            "server_total_ms": server_total_ms,
            "completion_tokens": completion_tokens,
            "throughput_tokens_per_sec": tokens_per_sec
        })

    # Save CSV
    csv_fieldnames = [
        "question_id", "status_code", "total_latency_seconds", "client_ttft_seconds",
        "server_ttft_ms", "server_total_ms", "completion_tokens", "throughput_tokens_per_sec"
    ]
    for path in [RESULTS_DIR / "latency_results.csv", EVAL_RESULTS_DIR / "latency_results.csv"]:
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=csv_fieldnames)
            writer.writeheader()
            writer.writerows(csv_rows)

    # Compute Statistical Metrics
    sorted_latencies = sorted(total_latencies)
    p50_latency = statistics.median(sorted_latencies) if sorted_latencies else 0.0
    p95_idx = math.ceil(len(sorted_latencies) * 0.95) - 1
    p95_latency = sorted_latencies[min(max(0, p95_idx), len(sorted_latencies) - 1)] if sorted_latencies else 0.0

    summary = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "sample_size": len(test_questions),
        "cold_start_latency_seconds": cold_start_latency,
        "latency_metrics": {
            "mean_total_latency_seconds": round(statistics.mean(total_latencies), 3) if total_latencies else None,
            "median_p50_latency_seconds": round(p50_latency, 3),
            "p95_latency_seconds": round(p95_latency, 3),
            "min_latency_seconds": round(min(total_latencies), 3) if total_latencies else None,
            "max_latency_seconds": round(max(total_latencies), 3) if total_latencies else None,
            "std_deviation_seconds": round(statistics.stdev(total_latencies), 3) if len(total_latencies) > 1 else 0.0
        },
        "ttft_metrics": {
            "streaming_supported": True,
            "mean_ttft_seconds": round(statistics.mean(ttft_values), 3) if ttft_values else None,
            "median_ttft_seconds": round(statistics.median(ttft_values), 3) if ttft_values else None,
            "min_ttft_seconds": round(min(ttft_values), 3) if ttft_values else None,
            "max_ttft_seconds": round(max(ttft_values), 3) if ttft_values else None
        },
        "throughput_metrics": {
            "mean_tokens_per_second": round(statistics.mean(throughputs), 2) if throughputs else None,
            "median_tokens_per_second": round(statistics.median(throughputs), 2) if throughputs else None,
            "max_tokens_per_second": round(max(throughputs), 2) if throughputs else None
        },
        "reliability": {
            "total_tested": len(test_questions),
            "successful": len(total_latencies),
            "timeouts": timeouts,
            "timeout_rate_percent": round(timeouts / len(test_questions) * 100, 2) if test_questions else 0.0
        }
    }

    for path in [RESULTS_DIR / "performance_summary.json", EVAL_RESULTS_DIR / "performance_summary.json"]:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

    logger.info(f"Performance benchmarking complete. P50 Latency: {p50_latency}s, P95: {p95_latency}s, Mean TTFT: {summary['ttft_metrics']['mean_ttft_seconds']}s.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=15, help="Number of samples for performance benchmarking")
    args = parser.parse_args()

    run_performance_benchmark(sample_size=args.samples)
