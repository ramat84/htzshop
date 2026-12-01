import asyncio
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import Request
from starlette.types import Message

from .contracts import ApiLimits, ApiRejection, ClientDisconnected


JSON_MEDIA_TYPE: re.Pattern[str] = re.compile(
    r'application/json(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-8|"utf-8"))?',
    re.IGNORECASE | re.ASCII,
)


class RepositoryFailure(Exception):
    pass


class RepositoryTimeout(TimeoutError):
    pass


class RequestGuard:
    def __init__(self, limits: ApiLimits, clock: Callable[[], float]) -> None:
        self._limits: ApiLimits = limits
        self._clock: Callable[[], float] = clock
        self._tokens: float = float(limits.rate_capacity)
        self._last_refill: float = clock()
        self._in_flight: int = 0

    @asynccontextmanager
    async def admission(self) -> AsyncIterator[None]:
        now: float = self._clock()
        if now > self._last_refill:
            self._tokens = min(
                float(self._limits.rate_capacity),
                self._tokens
                + (now - self._last_refill) * self._limits.rate_per_second,
            )
            self._last_refill = now
        if self._tokens < 1:
            retry_after: int = math.ceil(
                (1 - self._tokens) / self._limits.rate_per_second
            )
            raise ApiRejection(429, max(1, retry_after))
        async with self.capacity():
            self._tokens -= 1
            yield

    @asynccontextmanager
    async def capacity(self) -> AsyncIterator[None]:
        if self._in_flight >= self._limits.max_in_flight:
            raise ApiRejection(503, 1)

        self._in_flight += 1
        try:
            yield
        finally:
            self._in_flight -= 1

    async def read_body(self, request: Request, *, search: bool) -> bytes:
        if search:
            media_types: list[str] = request.headers.getlist("content-type")
            encodings: list[str] = request.headers.getlist("content-encoding")
            encoding: str = (
                encodings[0].strip(" \t").lower() if encodings else "identity"
            )
            if (
                len(media_types) != 1
                or not JSON_MEDIA_TYPE.fullmatch(media_types[0].strip(" \t"))
                or len(encodings) > 1
                or encoding != "identity"
            ):
                raise ApiRejection(415)

        cap: int = self._limits.max_body_bytes if search else 0
        over_cap_status: int = 413 if search else 400
        lengths: list[str] = request.headers.getlist("content-length")
        declared_length: int | None = None
        if lengths:
            length: str = lengths[0]
            if (
                len(lengths) != 1
                or not length.isascii()
                or not length.isdecimal()
            ):
                raise ApiRejection(400)
            digits: str = length.lstrip("0") or "0"
            cap_digits: str = str(cap)
            if (len(digits), digits) > (len(cap_digits), cap_digits):
                raise ApiRejection(over_cap_status)
            declared_length = int(digits)

        body: bytearray = bytearray()
        try:
            loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
            deadline: float = loop.time() + self._limits.body_timeout_seconds
            async with asyncio.timeout_at(deadline):
                while True:
                    event: Message = await request.receive()
                    if loop.time() >= deadline:
                        raise TimeoutError
                    if event["type"] == "http.disconnect":
                        raise ClientDisconnected
                    if event["type"] != "http.request":
                        raise RuntimeError("Unexpected ASGI event")
                    chunk: bytes = event.get("body", b"")
                    if len(body) + len(chunk) > cap:
                        raise ApiRejection(over_cap_status)
                    body.extend(chunk)
                    if not event.get("more_body", False):
                        break
        except TimeoutError:
            raise ApiRejection(408) from None
        if declared_length is not None and len(body) != declared_length:
            raise ApiRejection(400)
        return bytes(body)

    async def run_lookup[Result](
        self,
        request: Request,
        lookup: Callable[[], Awaitable[Result]],
    ) -> Result:
        async def run_repository() -> Result:
            try:
                return await lookup()
            except Exception:
                raise RepositoryFailure from None

        async def watch_disconnect() -> None:
            while True:
                event: Message = await request.receive()
                if event["type"] == "http.disconnect":
                    return

        repository_task: asyncio.Task[Result]
        repository_task = asyncio.create_task(run_repository())
        watcher_task: asyncio.Task[None]
        watcher_task = asyncio.create_task(watch_disconnect())
        try:
            done: set[asyncio.Task[Result] | asyncio.Task[None]]
            done, _ = await asyncio.wait(
                (repository_task, watcher_task),
                timeout=self._limits.repository_timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if watcher_task.done():
                watcher_task.result()
                raise ClientDisconnected
            if repository_task in done:
                return repository_task.result()
            raise RepositoryTimeout
        finally:
            task: asyncio.Task[Result] | asyncio.Task[None]
            for task in (repository_task, watcher_task):
                if not task.done():
                    task.cancel()
            cleanup: asyncio.Future[
                list[Result | None | BaseException]
            ]
            cleanup = asyncio.gather(
                repository_task, watcher_task, return_exceptions=True
            )
            cancellation: asyncio.CancelledError | None = None
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError as error:
                    cancellation = error
            if cancellation is not None:
                raise cancellation
