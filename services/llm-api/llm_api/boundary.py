import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Final
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from llm_api.client_address import client_address, is_allowed_host
from llm_api.errors import ApiError, Reason
from llm_api.limits import Capacity, ClientRateLimiter
from llm_api.messages import Outcome, envelope
from llm_api.request_log import RequestLog, RequestStats
from llm_api.settings import Settings

CONTEXT_KEY: Final[str] = "llm_api.context"
HEALTH_PATH: Final[str] = "/healthz"
HEALTH_HOST: Final[frozenset[str]] = frozenset({"llm-api"})
RETRY_AFTER_SECONDS: Final[int] = 2
ERROR_SEND_SECONDS: Final[int] = 2
POLICY_VIOLATION: Final[int] = 1008
FIXED_HEADERS: Final[dict[bytes, bytes]] = {
    b"content-type": b"application/json",
    b"cache-control": b"no-store",
    b"x-content-type-options": b"nosniff",
    b"content-security-policy": b"default-src 'none'; frame-ancestors 'none'",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    b"cross-origin-resource-policy": b"same-origin",
    b"connection": b"close",
}
REMOVED_HEADERS: Final[frozenset[bytes]] = frozenset(
    {*FIXED_HEADERS, b"server", b"x-powered-by"}
)
CROSS_ORIGIN_PREFIX: Final[bytes] = b"access-control-"
AGGREGATED_REASONS: Final[frozenset[Reason]] = frozenset(
    {
        Reason.HOST,
        Reason.CLIENT_RATE,
        Reason.OPEN_REQUESTS,
        Reason.GLOBAL_RATE,
        Reason.CONCURRENCY,
        Reason.WORKERS,
    }
)


@dataclass(frozen=True, slots=True)
class RequestContext:
    stats: RequestStats
    body_deadline: float
    extend_deadline: Callable[[], None]


def record_failure(stats: RequestStats, error: Exception) -> None:
    if isinstance(error, ApiError):
        stats.reason = error.reason
        stats.error_type = type(error.__cause__).__name__ if error.__cause__ else None
    else:
        stats.reason = Reason.INTERNAL
        stats.error_type = type(error).__name__


def refusal_headers(error: ApiError) -> dict[str, str]:
    headers: dict[str, str] = {}
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    if error.allow is not None:
        headers["Allow"] = error.allow
    return headers


class Boundary:
    def __init__(
        self,
        app: ASGIApp,
        settings: Settings,
        client_limiter: ClientRateLimiter,
        open_requests: Capacity,
        log: RequestLog,
    ) -> None:
        self._app: ASGIApp = app
        self._settings: Settings = settings
        self._client_limiter: ClientRateLimiter = client_limiter
        self._open_requests: Capacity = open_requests
        self._log: RequestLog = log

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        match scope["type"]:
            case "lifespan":
                await self._app(scope, receive, send)
            case "websocket":
                await send({"type": "websocket.close", "code": POLICY_VIOLATION})
            case "http":
                await self._handle(scope, receive, send)

    async def _handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        health: bool = scope["path"] == HEALTH_PATH and scope["method"] == "GET"
        started: float = asyncio.get_running_loop().time()
        stats: RequestStats = RequestStats(uuid4().hex, time.monotonic())
        exchange: _Exchange = _Exchange(
            send, stats, started, self._settings.request_timeout_seconds
        )
        try:
            try:
                self._admit(scope, health)
            except ApiError as error:
                record_failure(stats, error)
                await exchange.run(exchange.refuse(error))
                return
            try:
                scope[CONTEXT_KEY] = RequestContext(
                    stats, started + self._settings.body_timeout_seconds,
                    exchange.extend_deadline,
                )
                await exchange.run(self._app(scope, receive, exchange.send))
            finally:
                self._open_requests.release()
        finally:
            if not (health and exchange.status == 200 and stats.reason == Reason.OK):
                self._write_log(stats, exchange.status)

    def _admit(self, scope: Scope, health: bool) -> None:
        allowed: frozenset[str] = self._settings.allowed_hosts
        if health:
            allowed = allowed | HEALTH_HOST
        if not is_allowed_host(scope["headers"], allowed):
            raise ApiError(Outcome.UNKNOWN_PATH, Reason.HOST)
        if not health:
            peer: str | None = (scope.get("client") or (None, None))[0]
            wait: int = self._client_limiter.take(
                client_address(peer, scope["headers"], self._settings.trusted_proxies)
            )
            if wait:
                raise ApiError(Outcome.RATE_LIMITED, Reason.CLIENT_RATE, retry_after=wait)
        if not self._open_requests.try_acquire():
            raise ApiError(
                Outcome.OVERLOADED, Reason.OPEN_REQUESTS, retry_after=RETRY_AFTER_SECONDS
            )

    def _write_log(self, stats: RequestStats, status: int | None) -> None:
        if status is not None and stats.reason in AGGREGATED_REASONS:
            self._log.refused(stats.reason, status)
        else:
            self._log.finished(stats, status)


class _Exchange:
    def __init__(self, send: Send, stats: RequestStats, started: float, duration: int) -> None:
        self._send: Send = send
        self._stats: RequestStats = stats
        self._limit: asyncio.Timeout = asyncio.timeout_at(started + duration)
        self._retry_deadline: float = started + 2 * duration
        self.status: int | None = None

    def extend_deadline(self) -> None:
        self._limit.reschedule(self._retry_deadline)

    async def run(self, work: Awaitable[None]) -> None:
        try:
            async with self._limit:
                await work
        except Exception as error:
            record_failure(self._stats, error)
            if self._limit.expired():
                self._stats.reason = Reason.DEADLINE
            await self._answer_failure()

    async def refuse(self, error: ApiError) -> None:
        await self._answer(error.outcome, refusal_headers(error))

    async def send(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            message = {**message, "headers": _guarded_headers(message)}
        await self._send(message)

    async def _answer_failure(self) -> None:
        if self.status is not None:
            return
        with suppress(Exception):
            async with asyncio.timeout(ERROR_SEND_SECONDS):
                await self._answer(Outcome.SERVER_ERROR, {})

    async def _answer(self, outcome: Outcome, headers: dict[str, str]) -> None:
        body: bytes = envelope(outcome)
        fields: dict[str, str] = {**headers, "Content-Length": str(len(body))}
        await self.send(
            {
                "type": "http.response.start",
                "status": outcome.status,
                "headers": [
                    (name.lower().encode("ascii"), value.encode("ascii"))
                    for name, value in fields.items()
                ],
            }
        )
        await self.send({"type": "http.response.body", "body": body})


def _guarded_headers(message: Message) -> list[tuple[bytes, bytes]]:
    headers: list[tuple[bytes, bytes]] = [
        (name, value)
        for name, value in message.get("headers", ())
        if name.lower() not in REMOVED_HEADERS
        and not name.lower().startswith(CROSS_ORIGIN_PREFIX)
    ]
    headers.extend(FIXED_HEADERS.items())
    return headers
