import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

from ai_tutor.speech import latency_log
from ai_tutor.speech.latency_log import append_latency_record, append_latency_record_async


def test_append_latency_record_creates_directory_and_writes_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "stt_latency.jsonl"

    append_latency_record({"session_id": "session-1", "audio_duration_ms": 20}, log_path)

    assert log_path.parent.is_dir()
    assert json.loads(log_path.read_text()) == {
        "session_id": "session-1",
        "audio_duration_ms": 20,
    }


def test_records_go_to_the_log_dir_the_launcher_names(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(tmp_path / "logs"))

    append_latency_record({"session_id": "packaged"})

    assert (tmp_path / "logs" / "stt_latency.jsonl").is_file()


def test_concurrent_latency_records_remain_separate_json_objects(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "stt_latency.jsonl"
    records = [{"session_id": f"session-{index}", "audio_duration_ms": 20} for index in range(32)]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda record: append_latency_record(record, log_path), records))

    stored_records = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert {record["session_id"] for record in stored_records} == {
        record["session_id"] for record in records
    }


def test_latency_log_rotation_retains_recent_records(tmp_path: Path, monkeypatch) -> None:
    log_path = tmp_path / "stt_latency.jsonl"
    monkeypatch.setattr(latency_log, "MAX_LOG_BYTES", 64)
    monkeypatch.setattr(latency_log, "BACKUP_COUNT", 3)

    for index in range(12):
        append_latency_record({"session_id": f"session-{index}", "audio_ms": index}, log_path)

    retained_paths = [log_path, *(log_path.with_name(f"{log_path.name}.{n}") for n in range(1, 4))]
    retained = [
        json.loads(line)
        for path in retained_paths
        if path.exists()
        for line in path.read_text().splitlines()
    ]
    assert len(retained) >= 4
    assert {item["session_id"] for item in retained} == {
        f"session-{index}" for index in range(12 - len(retained), 12)
    }
    assert all(path.stat().st_size <= 128 for path in retained_paths if path.exists())


def test_concurrent_writes_during_rotation_preserve_records(
    tmp_path: Path, monkeypatch
) -> None:
    log_path = tmp_path / "stt_latency.jsonl"
    monkeypatch.setattr(latency_log, "MAX_LOG_BYTES", 1024)
    monkeypatch.setattr(latency_log, "BACKUP_COUNT", 5)
    records = [
        {"session_id": f"concurrent-{index}", "detail": "x" * 24}
        for index in range(64)
    ]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda record: append_latency_record(record, log_path), records))

    retained_paths = [log_path, *(log_path.with_name(f"{log_path.name}.{n}") for n in range(1, 6))]
    stored = [
        json.loads(line)
        for path in retained_paths
        if path.exists()
        for line in path.read_text().splitlines()
    ]
    assert {record["session_id"] for record in stored} == {
        record["session_id"] for record in records
    }


def test_async_latency_write_keeps_event_loop_responsive(monkeypatch) -> None:
    completed = False

    def slow_write(record, path=None) -> None:
        del record, path
        time.sleep(0.05)

    monkeypatch.setattr(latency_log, "append_latency_record", slow_write)

    async def exercise() -> int:
        nonlocal completed
        ticks = 0

        async def ticker() -> None:
            nonlocal ticks
            while not completed:
                ticks += 1
                await asyncio.sleep(0.005)

        ticker_task = asyncio.create_task(ticker())
        await append_latency_record_async({"session_id": "async"})
        completed = True
        await ticker_task
        return ticks

    assert asyncio.run(exercise()) > 1
