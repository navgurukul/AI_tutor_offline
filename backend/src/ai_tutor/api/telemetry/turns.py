"""The TurnLog the API runs: `turn.completed`, turns-backend.csv and prompts.jsonl (15 §4).

Each turn's record becomes one log event and one CSV row, built from the same values. Files are
written by one background thread. A write that fails is a warning: a latency log must never be
the reason a lesson stops (POC).
"""

import csv
import json
import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from ai_tutor.api.telemetry.logs import LoggingSettings
from ai_tutor.api.telemetry.run import RunIdentity
from ai_tutor.common.logs import log_event
from ai_tutor.common.telemetry import PromptCapture, TurnRecord
from ai_tutor.telemetry import runtime

logger = logging.getLogger(__name__)

TURNS_FILE = "turns-backend.csv"
PROMPTS_FILE = "prompts.jsonl"

# The POC's columns first, in its order, then v1's. Add columns at the end; never repurpose one
# (15 §4.2): every latency number of the project was measured in these.
COLUMNS = (
    "ts_utc",
    "turn_id",
    "session_id",
    "question_chars",
    "history_msgs",
    "retrieval_ms",
    "sources",
    "context_chars",
    "prompt_tokens",
    "prefill_ms",
    "ttft_ms",
    "completion_tokens",
    "generation_ms",
    "tokens_per_second",
    "load_ms",
    "total_ms",
    "answer_chars",
    "profile",
    "chat_model",
    "status",
    "finish_reason",
    "error_code",
    "last_stage",
    "accept_ms",
    "passages_read",
    "prompt_chars",
    "max_gap_ms",
    "idle_s",
    "power",
    "free_ram_mb",
    "template_set",
    "profile_hash",
    "app_version",
    "run_label",
    "cached_prompt_tokens",
    "interaction",
    "guardrail_in",
    "guardrail_out",
)


class FileTurnLog:
    def __init__(self, settings: LoggingSettings, log_dir: Path, run: RunIdentity) -> None:
        self._settings = settings
        self._run = run
        self.captures_prompts = settings.capture_prompts and not run.packaged
        if settings.capture_prompts and run.packaged:
            logger.warning("logging.capture_prompts is off in a packaged build (15 §8)")
        self._csv = CsvFile(log_dir / TURNS_FILE, COLUMNS) if settings.turn_csv else None
        self._prompts = log_dir / PROMPTS_FILE
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="turn-log")

    def record(self, turn: TurnRecord, extra: Mapping[str, object] | None = None) -> None:
        try:
            row = self.row(turn)
            slow = self._slow(turn)
            fields = {key: value for key, value in row.items() if key != "ts_utc"}
            if slow:
                fields["slow"] = slow
            level = logging.WARNING if slow else logging.INFO
            event = "turn.completed"
            if runtime.state.enabled:  # telemetry-hook: one event per turn, named by its outcome
                fields.update(extra or {})
                if turn.status != "completed":
                    event = "turn.failed"
                    level = logging.ERROR if turn.status == "failed" else logging.WARNING
            log_event(logger, event, _summary(turn), level=level, **fields)
            if self._csv is not None:
                self._writer.submit(self._csv.append, row)
        except Exception:  # recording a turn must never fail it
            logger.exception("Could not record turn %s", turn.turn_id)

    def capture(self, prompt: PromptCapture) -> None:
        if not self.captures_prompts:
            return
        line = {
            "ts": _now().isoformat().replace("+00:00", "Z"),
            "turn_id": prompt.turn_id,
            "session_id": prompt.session_id,
            "chat_model": prompt.chat_model,
            "template_set": prompt.template_set,
            "interaction": prompt.interaction,
            "status": prompt.status,
            "temperature": prompt.temperature,
            "max_tokens": prompt.max_tokens,
            "messages": [{"role": role, "content": content} for role, content in prompt.messages],
            "answer": prompt.answer,
        }
        try:
            self._writer.submit(_append_line, self._prompts, json.dumps(line, ensure_ascii=False))
        except RuntimeError:  # shutting down
            pass

    def row(self, turn: TurnRecord) -> dict[str, object]:
        run = self._run
        return {
            "ts_utc": _now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "turn_id": turn.turn_id,
            "session_id": turn.session_id,
            "question_chars": turn.question_chars,
            "history_msgs": turn.history_msgs,
            "retrieval_ms": turn.retrieval_ms,
            "sources": turn.sources,
            "context_chars": turn.context_chars,
            "prompt_tokens": turn.prompt_tokens,
            "prefill_ms": turn.prefill_ms,
            "ttft_ms": turn.ttft_ms,
            "completion_tokens": turn.completion_tokens,
            "generation_ms": turn.generation_ms,
            "tokens_per_second": turn.tokens_per_second,
            "load_ms": turn.load_ms,
            "total_ms": turn.total_ms,
            "answer_chars": turn.answer_chars,
            "profile": run.profile,
            "chat_model": turn.chat_model,
            "status": turn.status,
            "finish_reason": turn.finish_reason,
            "error_code": turn.error_code,
            "last_stage": turn.last_stage,
            "accept_ms": turn.accept_ms,
            "passages_read": turn.passages_read,
            "prompt_chars": turn.prompt_chars,
            "max_gap_ms": turn.max_gap_ms,
            "idle_s": turn.idle_s,
            "power": turn.power,
            "free_ram_mb": turn.free_ram_mb,
            "template_set": turn.template_set,
            "profile_hash": run.profile_hash,
            "app_version": run.app_version,
            "run_label": run.run_label,
            "cached_prompt_tokens": turn.cached_prompt_tokens,
            "interaction": turn.interaction,
            "guardrail_in": turn.guardrail_in,
            "guardrail_out": turn.guardrail_out,
        }

    def close(self) -> None:
        """Waits for the rows still being written."""
        self._writer.shutdown(wait=True)

    def _slow(self, turn: TurnRecord) -> list[str]:
        slow = []
        if turn.ttft_ms is not None and turn.ttft_ms > self._settings.slow_ttft_ms:
            slow.append("ttft")
        if turn.total_ms is not None and turn.total_ms > self._settings.slow_total_ms:
            slow.append("total")
        return slow


class CsvFile:
    """Appends rows under a fixed header. Used from one writer thread only.

    A file whose header is not this one is set aside first, never appended to: rows under an
    older header shift every value along and still look plausible (POC benchmark). At the first
    write in a new month the file is set aside too, so old months can be deleted (06 §7).
    """

    def __init__(self, path: Path, columns: Sequence[str]) -> None:
        self._path = path
        self._columns = list(columns)
        self._header_checked = False

    def append(self, row: Mapping[str, object]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._make_room()
            new = not self._path.exists()
            # utf-8-sig: the byte-order mark makes Excel read UTF-8. Python writes it only into a
            # new file, never on append.
            with self._path.open("a", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                if new:
                    writer.writerow(self._columns)
                writer.writerow([_cell(row.get(column)) for column in self._columns])
        except OSError as error:
            logger.warning("Could not write %s: %s", self._path.name, error)
        except Exception:  # nobody reads the writer thread's results: this is the only trace
            logger.exception("Could not write %s", self._path.name)

    def _make_room(self) -> None:
        if not self._path.exists():
            return
        if not self._header_checked:
            try:
                with self._path.open(encoding="utf-8-sig", newline="") as file:
                    header = next(csv.reader(file), [])
            except (UnicodeDecodeError, csv.Error):  # re-saved in another encoding, as by Excel
                header = []
            if header != self._columns:
                self._set_aside(f"old-{_now():%Y%m%d-%H%M%S}")
            self._header_checked = True  # only once it is safe to append
            if not self._path.exists():
                return
        written = datetime.fromtimestamp(self._path.stat().st_mtime, UTC)
        if f"{written:%Y-%m}" != f"{_now():%Y-%m}":
            self._set_aside(f"{written:%Y-%m}")

    def _set_aside(self, suffix: str) -> None:
        target = self._path.with_name(f"{self._path.stem}-{suffix}{self._path.suffix}")
        if target.exists():
            target = target.with_name(f"{target.stem}-{_now():%Y%m%d-%H%M%S}{target.suffix}")
        self._path.rename(target)
        logger.info("Set %s aside as %s", self._path.name, target.name)


def _append_line(path: Path, line: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(line + "\n")
    except OSError as error:
        logger.warning("Could not write %s: %s", path.name, error)
    except Exception:  # as in CsvFile.append
        logger.exception("Could not write %s", path.name)


def _summary(turn: TurnRecord) -> str:
    if turn.status == "completed":
        return (
            f"turn completed: ttft {turn.ttft_ms} ms, total {turn.total_ms} ms, "
            f"prompt {turn.prompt_tokens} tokens, answer {turn.answer_chars} chars"
        )
    if turn.status == "failed":
        return f"turn failed at {turn.last_stage}: {turn.error_code}"
    return f"turn cancelled at {turn.last_stage}"


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def _now() -> datetime:
    return datetime.now(UTC)
