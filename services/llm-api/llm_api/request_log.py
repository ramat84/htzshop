import json
import logging
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from llm_api.errors import Reason

LOGGER_NAME: Final[str] = "llm_api"
SILENT_LOGGERS: Final[tuple[str, ...]] = (
    "botocore",
    "boto3",
    "urllib3",
    "s3transfer",
    "httpx2",
    "httpcore2",
    "asyncio",
    "fastapi",
)
REFUSAL_WINDOW_SECONDS: Final[float] = 1.0
FIRST_ERROR_STATUS: Final[int] = 500


@dataclass(slots=True)
class RequestStats:
    request_id: str
    started: float
    llm_calls: int = 0
    searches: int = 0
    reason: Reason = Reason.INTERNAL
    error_type: str | None = None


@dataclass(slots=True)
class _Refusals:
    written: float
    count: int = 0


class RequestLog:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._logger: logging.Logger = logging.getLogger(LOGGER_NAME)
        self._clock: Callable[[], float] = clock
        self._refusals: dict[Reason, _Refusals] = {}

    def finished(self, stats: RequestStats, status: int | None) -> None:
        self._write(
            status,
            {
                "request_id": stats.request_id,
                "status": status,
                "reason": stats.reason,
                "duration_ms": round((self._clock() - stats.started) * 1000),
                "llm_calls": stats.llm_calls,
                "searches": stats.searches,
                "error_type": stats.error_type,
            },
        )

    def refused(self, reason: Reason, status: int) -> None:
        now: float = self._clock()
        refusals: _Refusals = self._refusals.setdefault(
            reason, _Refusals(now - REFUSAL_WINDOW_SECONDS)
        )
        refusals.count += 1
        if now - refusals.written < REFUSAL_WINDOW_SECONDS:
            return
        self._write(status, {"status": status, "reason": reason, "count": refusals.count})
        refusals.written = now
        refusals.count = 0

    def _write(self, status: int | None, fields: dict[str, str | int | None]) -> None:
        failed: bool = status is not None and status >= FIRST_ERROR_STATUS
        level: int = logging.ERROR if failed else logging.INFO
        line: dict[str, str | int | None] = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": logging.getLevelName(level),
            **fields,
        }
        self._logger.log(level, "%s", json.dumps(line, ensure_ascii=True))


def configure_logging() -> None:
    handler: logging.Handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger: logging.Logger = logging.getLogger(LOGGER_NAME)
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for name in SILENT_LOGGERS:
        silent: logging.Logger = logging.getLogger(name)
        silent.handlers = [logging.NullHandler()]
        silent.setLevel(logging.CRITICAL + 1)
        silent.propagate = False
