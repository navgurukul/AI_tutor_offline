import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ai_tutor.speech.latency_log import append_latency_record


def test_append_latency_record_creates_directory_and_writes_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "stt_latency.jsonl"

    append_latency_record({"session_id": "session-1", "audio_duration_ms": 20}, log_path)

    assert log_path.parent.is_dir()
    assert json.loads(log_path.read_text()) == {
        "session_id": "session-1",
        "audio_duration_ms": 20,
    }


def test_concurrent_latency_records_remain_separate_json_objects(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "stt_latency.jsonl"
    records = [{"session_id": f"session-{index}", "final_transcript": "hello"} for index in range(32)]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda record: append_latency_record(record, log_path), records))

    stored_records = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert {record["session_id"] for record in stored_records} == {
        record["session_id"] for record in records
    }
