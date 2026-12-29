"""Logging for tutor-api: backend.log as JSON lines, a readable console, and the queue (15 §3).

The event loop only puts a record on a queue. One thread formats it and writes it to the
console and the file, so a slow disk never delays an answer (15 §9).
"""

import copy
import json
import logging
import logging.handlers
import queue
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_tutor.common.logs import CONTEXT_IDS, turn_id
from ai_tutor.common.path_redaction import redact_text, redact_value
from ai_tutor.common.profile import ProfileError
from ai_tutor.telemetry import runtime
from ai_tutor.telemetry.redact import format_without_messages

LOG_FILE = "backend.log"
ROTATE_BYTES = 10 * 1024 * 1024
ROTATE_KEEP = 5

_CONSOLES = ("pretty", "json", "off")
_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class LoggingSettings:
    """The profile's [logging] section. A profile without one logs to the console only."""

    level: str = "INFO"  # for every ai_tutor.* logger
    levels: str = ""  # per logger, such as "ai_tutor.llm=DEBUG,ai_tutor.tutor=DEBUG"
    console: str = "pretty"  # pretty | json | off
    file: bool = False  # backend.log in the log directory
    turn_csv: bool = False  # turns-backend.csv in the log directory
    capture_prompts: bool = False  # prompts.jsonl; refused in a packaged build (15 §8)
    slow_ttft_ms: int = 6500  # the p90 targets in 01 §5.1: a turn over either is a WARNING
    slow_total_ms: int = 20000
    # Telemetry feature (docs/telemetry): a second, small file that keeps DEBUG so a failed turn
    # can be followed stage by stage, while backend.log and the console stay at `level`.
    debug_log: bool = False
    debug_level: str = "DEBUG"
    debug_file: str = "debug.log"
    debug_rotate_mb: int = 5
    debug_keep: int = 2
    log_file: str = LOG_FILE
    console_level: str = ""  # empty: the same as `level`
    # `http.request` lines: INFO only for an error, a slow or a write request; the rest DEBUG.
    slow_ms: int = 1000
    quiet_routes: str = "/api/v2/online,/health,/api/v1/ready,/api/v2/telemetry,/api/v2/telemetry/*"

    def __post_init__(self) -> None:
        _check_level("logging.level", self.level)
        _check_level("logging.debug_level", self.debug_level)
        if self.console_level:
            _check_level("logging.console_level", self.console_level)
        if self.console not in _CONSOLES:
            raise ProfileError(f"logging.console: expected one of {', '.join(_CONSOLES)}")
        self.logger_levels()

    def logger_levels(self) -> dict[str, str]:
        """Every logger whose level the profile sets, ai_tutor first."""
        found = {"ai_tutor": self.level.upper()}
        for item in filter(None, (part.strip() for part in self.levels.split(","))):
            name, _, level = item.partition("=")
            _check_level(f"logging.levels.{name.strip()}", level)
            found[name.strip()] = level.strip().upper()
        return found


class Logging:
    """What configure_logging() installed, so shutdown can flush it and put things back."""

    def __init__(
        self,
        handoff: logging.Handler | None,
        listener: logging.handlers.QueueListener | None,
        handlers: list[logging.Handler],
        uvicorn: list[tuple[logging.Logger, list[logging.Handler], bool, bool]],
    ) -> None:
        self._handoff = handoff
        self._listener = listener
        self._handlers = handlers
        self._uvicorn = uvicorn

    def close(self) -> None:
        if self._handoff is not None:
            logging.getLogger().removeHandler(self._handoff)
        if self._listener is not None:
            self._listener.stop()  # writes what is still queued
        for handler in self._handlers:
            handler.close()
        for logger, handlers, propagate, disabled in self._uvicorn:
            logger.handlers[:] = handlers
            logger.propagate, logger.disabled = propagate, disabled


def configure_logging(settings: LoggingSettings, log_dir: Path) -> Logging:
    handlers: list[logging.Handler] = []
    floor = _Floor(settings) if settings.debug_log else None
    if settings.console != "off":
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(
            ConsoleFormatter() if settings.console == "pretty" else JsonFormatter()
        )
        if floor is not None:
            console.addFilter(floor.for_console())
        handlers.append(console)
    if settings.file:
        log_dir.mkdir(parents=True, exist_ok=True)
        file = logging.handlers.RotatingFileHandler(
            log_dir / settings.log_file,
            maxBytes=ROTATE_BYTES,
            backupCount=ROTATE_KEEP,
            encoding="utf-8",
        )
        file.setFormatter(JsonFormatter())
        if floor is not None:
            file.addFilter(floor.for_file())
        handlers.append(file)
    if settings.debug_log:  # telemetry-hook
        log_dir.mkdir(parents=True, exist_ok=True)
        debug = logging.handlers.RotatingFileHandler(
            log_dir / settings.debug_file,
            maxBytes=settings.debug_rotate_mb * 1024 * 1024,
            backupCount=settings.debug_keep,
            encoding="utf-8",
        )
        debug.setLevel(settings.debug_level.upper())
        debug.setFormatter(JsonFormatter())
        handlers.append(debug)

    for name, level in settings.logger_levels().items():
        if settings.debug_log and name.startswith("ai_tutor"):
            level = "DEBUG"  # the handlers above apply `level` and `levels`; debug.log needs all
        logging.getLogger(name).setLevel(level)
    if not handlers:  # warnings still reach the console through logging's last resort
        return Logging(None, None, [], [])

    root = logging.getLogger()
    # Other libraries log warnings only: httpx alone writes a line for every request at INFO.
    root.setLevel(logging.WARNING)
    handoff = _Handoff(queue.SimpleQueue())
    handoff.addFilter(_ContextIds())
    listener = logging.handlers.QueueListener(handoff.queue, *handlers, respect_handler_level=True)
    uvicorn = _take_over_uvicorn()
    root.addHandler(handoff)
    listener.start()
    return Logging(handoff, listener, handlers, uvicorn)


class _Floor:
    """With debug.log on, the loggers pass everything and each handler applies its own floor:
    the profile's `level` and `levels` for backend.log, `console_level` for the console."""

    def __init__(self, settings: LoggingSettings) -> None:
        self._file = settings.logger_levels()
        self._console = dict(self._file)
        if settings.console_level:
            self._console["ai_tutor"] = settings.console_level.upper()

    def for_file(self) -> logging.Filter:
        return _FloorFilter(self._file)

    def for_console(self) -> logging.Filter:
        return _FloorFilter(self._console)


class _FloorFilter(logging.Filter):
    def __init__(self, levels: dict[str, str]) -> None:
        super().__init__()
        self._levels = {name: logging.getLevelName(level) for name, level in levels.items()}

    def filter(self, record: logging.LogRecord) -> bool:
        name = record.name
        while name:
            level = self._levels.get(name)
            if level is not None:
                return record.levelno >= level
            name = name.rpartition(".")[0]
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, then the event, ids and fields."""

    def format(self, record: logging.LogRecord) -> str:
        when = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        line: dict[str, object] = {
            "ts": when.replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        event = getattr(record, "event", None)
        if event:
            line["event"] = event
        for name in CONTEXT_IDS:
            value = getattr(record, name, None)
            if value:
                line[name] = value
        if record.exc_text:
            line["exc"] = record.exc_text
        for key, value in _fields(record).items():
            line.setdefault(key, value)
        return json.dumps(line, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    """09:41:12.503 INFO    tutor.turns  turn.stage stage=retrieved at_ms=64  turn=9a1e4c2b"""

    def format(self, record: logging.LogRecord) -> str:
        when = datetime.fromtimestamp(record.created, UTC).astimezone().strftime("%H:%M:%S.%f")[:-3]
        name = record.name.removeprefix("ai_tutor.")
        text = record.getMessage()
        event = getattr(record, "event", None)
        if event and text == event:  # no sentence of its own: show the fields
            values = " ".join(f"{k}={v}" for k, v in _fields(record).items() if v is not None)
            text = f"{event} {values}".rstrip()
        line = f"{when} {record.levelname:<7} {name}  {text}"
        turn = getattr(record, "turn_id", None)
        if turn:
            line += f"  turn={turn[:8]}"
        if record.exc_text:
            line += f"\n{record.exc_text}"
        return line


class _ContextIds(logging.Filter):
    """Copies the context ids onto a record. It runs on the logging thread, before the queue."""

    def filter(self, record: logging.LogRecord) -> bool:
        for name, variable in CONTEXT_IDS.items():
            if getattr(record, name, None) is None:
                setattr(record, name, variable.get())
        if record.device_id is None:  # telemetry-hook: set once at start, not per request
            record.device_id = runtime.state.extras.get("device_id")
        return True


class _Handoff(logging.handlers.QueueHandler):
    """Queues a copy of the record with its message and stack trace already turned into text.

    The base class folds the stack trace into the message; the JSON line keeps it apart.
    """

    _traceback = logging.Formatter()

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        record = copy.copy(record)
        record.msg, record.args = redact_text(record.getMessage()), None
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            record.fields = redact_value(fields)  # no folder path, user name or token in a log
        if record.exc_info:
            if runtime.state.enabled and turn_id.get():  # telemetry-hook
                # On a turn the exception's message could hold the student's words: class names only.
                record.exc_text = format_without_messages(record.exc_info)
            record.exc_text = record.exc_text or self._traceback.formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        return record


def _take_over_uvicorn() -> list[tuple[logging.Logger, list[logging.Handler], bool, bool]]:
    """Sends uvicorn's lines through these handlers. Its access log is off: `http.request`
    replaces it, with the request id and the route. Returns what to put back on close."""
    saved = []
    for name, keep in (("uvicorn", True), ("uvicorn.error", True), ("uvicorn.access", False)):
        logger = logging.getLogger(name)
        saved.append((logger, list(logger.handlers), logger.propagate, logger.disabled))
        logger.handlers.clear()
        logger.propagate, logger.disabled = keep, not keep
    return saved


def _fields(record: logging.LogRecord) -> dict[str, object]:
    fields = getattr(record, "fields", None)
    return fields if isinstance(fields, dict) else {}


def _check_level(path: str, level: str) -> None:
    if level.strip().upper() not in _LEVELS:
        raise ProfileError(f"{path}: expected one of {', '.join(_LEVELS)}, got {level!r}")
