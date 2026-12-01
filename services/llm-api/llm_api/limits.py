import math
from array import array
from asyncio import CancelledError
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from hashlib import blake2b
from ipaddress import IPv4Address, IPv6Address
from threading import Lock
from typing import Final

from llm_api.errors import ServiceError

CLIENT_SLOTS: Final[int] = 4096
IPV6_GROUP_BYTES: Final[int] = 8
DIGEST_BYTES: Final[int] = 8
SECONDS_PER_MINUTE: Final[int] = 60


class TokenBuckets:
    def __init__(
        self, slots: int, per_minute: int, burst: int, clock: Callable[[], float]
    ) -> None:
        self._rate: float = per_minute / SECONDS_PER_MINUTE
        self._burst: int = burst
        self._clock: Callable[[], float] = clock
        self._levels: array[float] = array("d", [burst]) * slots
        self._updated: array[float] = array("d", [clock()]) * slots

    def take(self, slot: int) -> int:
        now: float = self._clock()
        refill: float = max(0.0, now - self._updated[slot]) * self._rate
        level: float = min(self._burst, self._levels[slot] + refill)
        allowed: bool = level >= 1
        self._levels[slot] = level - 1 if allowed else level
        self._updated[slot] = now
        return 0 if allowed else max(1, math.ceil((1 - level) / self._rate))


class ClientRateLimiter:
    def __init__(
        self, per_minute: int, burst: int, clock: Callable[[], float], secret: bytes
    ) -> None:
        self._buckets: TokenBuckets = TokenBuckets(CLIENT_SLOTS, per_minute, burst, clock)
        self._secret: bytes = secret

    def take(self, client: IPv4Address | IPv6Address | None) -> int:
        return self._buckets.take(self._slot(client))

    def _slot(self, client: IPv4Address | IPv6Address | None) -> int:
        group: bytes
        match client:
            case None:
                group = b""
            case IPv6Address(ipv4_mapped=None):
                group = client.packed[:IPV6_GROUP_BYTES]
            case IPv6Address(ipv4_mapped=mapped):
                group = mapped.packed
            case _:
                group = client.packed
        digest: bytes = blake2b(group, key=self._secret, digest_size=DIGEST_BYTES).digest()
        return int.from_bytes(digest) % CLIENT_SLOTS


class Capacity:
    def __init__(self, limit: int) -> None:
        self._limit: int = limit
        self._used: int = 0
        self._lock: Lock = Lock()

    @property
    def used(self) -> int:
        return self._used

    def try_acquire(self) -> bool:
        with self._lock:
            if self._used >= self._limit:
                return False
            self._used += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._used -= 1


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    def __init__(self, failures: int, open_seconds: int, clock: Callable[[], float]) -> None:
        self._limit: int = failures
        self._open_seconds: int = open_seconds
        self._clock: Callable[[], float] = clock
        self._failures: int = 0
        self._opened_at: float | None = None
        self._probing: bool = False

    @contextmanager
    def guard(self, service_timeout: float = math.inf) -> Iterator[None]:
        started: float = self._clock()
        probe: bool = self._admit(started)
        try:
            yield
        except ServiceError as error:
            self._ended(probe, failed=error.counts_for_breaker)
            raise
        except CancelledError:
            self._ended(probe, failed=self._clock() - started >= service_timeout)
            raise
        except BaseException:
            self._ended(probe, failed=False)
            raise
        else:
            self._succeeded(probe)

    def _admit(self, now: float) -> bool:
        if self._opened_at is None:
            return False
        if self._probing or now - self._opened_at < self._open_seconds:
            raise CircuitOpen
        self._probing = True
        return True

    def _ended(self, probe: bool, *, failed: bool) -> None:
        if probe:
            self._probing = False
        if failed and probe:
            self._opened_at = self._clock()
        elif failed and self._opened_at is None:
            self._failures += 1
            if self._failures >= self._limit:
                self._opened_at = self._clock()

    def _succeeded(self, probe: bool) -> None:
        if probe:
            self._probing = False
            self._opened_at = None
        if self._opened_at is None:
            self._failures = 0
