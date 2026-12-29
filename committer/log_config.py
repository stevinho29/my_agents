import json
import logging
import logging.config
import sys
from collections.abc import Callable
from typing import Any, Literal

# attributes present on every LogRecord: anything else was passed through `extra`
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line; `extra` fields (thread_id, run_id, ...) become keys."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S")
            + f".{int(record.msecs):03d}",
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "line": record.lineno,
            "message": record.getMessage(),
        }
        payload.update(
            {k: v for k, v in record.__dict__.items() if k not in _STANDARD_ATTRS}
        )
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


LOGGING_CONFIG: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": JsonFormatter}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": sys.stdout,
            "formatter": "json",
            "level": "DEBUG",
        },
    },
    "loggers": {
        "committer": {"handlers": ["console"], "level": "DEBUG", "propagate": False},
    },
}


def setup_logging() -> None:
    logging.config.dictConfig(LOGGING_CONFIG)


logger = logging.getLogger("committer")


def format_log(
    runtime: Any,
    text: str,
    log_level: Literal["debug", "info", "warning", "error", "exception"] = "info",
    **fields,
):
    """Structured log: thread_id / run_id and any extra `fields` become JSON keys."""
    log: Callable = getattr(logger, log_level)
    log(
        text,
        extra={
            "thread_id": runtime.execution_info.thread_id,
            "run_id": runtime.execution_info.run_id,
            **fields,
        },
        stacklevel=2,
    )
