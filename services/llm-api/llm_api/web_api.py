import asyncio
import json
import math
import re
from typing import Final, NoReturn, Protocol

import httpx2

from llm_api.errors import Reason, ServiceError
from llm_api.limits import CircuitBreaker, CircuitOpen
from llm_api.messages import JsonValue

SEARCH_PATH: Final[str] = "/api/products/search"
CONNECT_TIMEOUT_SECONDS: Final[int] = 1
MAX_ANSWER_BYTES: Final[int] = 262144
MAX_NESTING: Final[int] = 8
MAX_INTEGER_ID: Final[int] = 2**63 - 1
FOUND_STATUS: Final[int] = 200
NOT_FOUND_STATUS: Final[int] = 404
ANSWER_FIELDS: Final[frozenset[str]] = frozenset({"status_code", "status_text", "results"})
TEXT_ID: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_-]{1,64}")
STRING_OR_BRACKET: Final[re.Pattern[bytes]] = re.compile(
    rb'"(?:[^"\\]|\\.)*+"?|[][{}]', re.DOTALL
)
REQUEST_HEADERS: Final[dict[str, str]] = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Accept-Encoding": "identity",
}

type Product = dict[str, JsonValue]


class WebApi(Protocol):
    async def search(self, terms: tuple[str, ...]) -> list[Product]: ...

    async def close(self) -> None: ...


class HttpWebApi:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: int,
        connections: int,
        breaker: CircuitBreaker,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        retrieval: bool = True,
    ) -> None:
        self._url: str = base_url + SEARCH_PATH
        self._timeout_seconds: int = timeout_seconds
        self._connections: int = connections
        self._breaker: CircuitBreaker = breaker
        self._transport: httpx2.AsyncBaseTransport | None = transport
        self._slots: asyncio.Semaphore = asyncio.Semaphore(connections)
        self._headers: dict[str, str] = (
            {**REQUEST_HEADERS, "X-HTZShop-Retrieval": "1"} if retrieval else REQUEST_HEADERS
        )

    async def search(self, terms: tuple[str, ...]) -> list[Product]:
        try:
            with self._breaker.guard(self._timeout_seconds):
                return await self._bounded_search(terms)
        except CircuitOpen:
            raise ServiceError(Reason.WEB_API_BREAKER) from None

    async def close(self) -> None:
        if self._transport is not None:
            await self._transport.aclose()

    async def _bounded_search(self, terms: tuple[str, ...]) -> list[Product]:
        try:
            async with asyncio.timeout(self._timeout_seconds), self._slots:
                response: httpx2.Response = await self._send(terms)
                try:
                    body: bytes = await _read_answer(response)
                finally:
                    await response.aclose()
        except (TimeoutError, httpx2.TimeoutException) as error:
            raise _failure(Reason.WEB_API_TIMEOUT) from error
        except httpx2.TransportError as error:
            raise _failure(Reason.WEB_API_UNAVAILABLE) from error
        return parse_answer(response.status_code, body)

    async def _send(self, terms: tuple[str, ...]) -> httpx2.Response:
        request: httpx2.Request = httpx2.Request(
            "POST",
            self._url,
            headers=self._headers,
            content=json.dumps({"q": terms}, ensure_ascii=False).encode(),
            extensions={
                "timeout": {
                    "connect": CONNECT_TIMEOUT_SECONDS,
                    "read": self._timeout_seconds,
                    "write": self._timeout_seconds,
                    "pool": self._timeout_seconds,
                }
            },
        )
        try:
            return await self._connected_transport().handle_async_request(request)
        except (httpx2.NetworkError, httpx2.RemoteProtocolError) as error:
            raise _failure(Reason.WEB_API_UNAVAILABLE, retryable=True) from error

    def _connected_transport(self) -> httpx2.AsyncBaseTransport:
        if self._transport is None:
            self._transport = httpx2.AsyncHTTPTransport(
                trust_env=False,
                retries=0,
                limits=httpx2.Limits(
                    max_connections=self._connections,
                    max_keepalive_connections=self._connections,
                ),
            )
        return self._transport


def parse_answer(http_status: int, body: bytes) -> list[Product]:
    _check_status(http_status)
    match _parse_json(body):
        case {
            "status_code": int(status),
            "status_text": str(),
            "results": list(results),
        } as answer if (
            answer.keys() == ANSWER_FIELDS
            and not isinstance(status, bool)
            and status == http_status
            and (status == FOUND_STATUS or not results)
            and all(isinstance(product, dict) for product in results)
        ):
            return [
                product
                for product in results
                if isinstance(product, dict) and product_key(product) is not None
            ]
    raise _failure(Reason.WEB_API_INVALID)


def product_key(product: Product) -> str | None:
    match product.get("id"):
        case bool():
            return None
        case int(number) if -MAX_INTEGER_ID - 1 <= number <= MAX_INTEGER_ID:
            return str(number)
        case str(text) if TEXT_ID.fullmatch(text):
            return text
        case _:
            return None


async def _read_answer(response: httpx2.Response) -> bytes:
    _check_status(response.status_code)
    encodings: list[str] = response.headers.get_list("content-encoding")
    if any(encoding.lower() != "identity" for encoding in encodings):
        raise _failure(Reason.WEB_API_INVALID)
    body: bytearray = bytearray()
    async for chunk in response.stream:
        if len(body) + len(chunk) > MAX_ANSWER_BYTES:
            raise _failure(Reason.WEB_API_INVALID)
        body += chunk
    return bytes(body)


def _check_status(http_status: int) -> None:
    if http_status not in (FOUND_STATUS, NOT_FOUND_STATUS):
        raise _failure(Reason.WEB_API_STATUS)


def _parse_json(body: bytes) -> JsonValue:
    if _nesting(body) > MAX_NESTING:
        raise _failure(Reason.WEB_API_INVALID)
    try:
        value: JsonValue = json.loads(
            body.decode("utf-8"), parse_float=_finite, parse_constant=_refuse_constant
        )
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError) as error:
        raise _failure(Reason.WEB_API_INVALID) from error
    return value


def _nesting(body: bytes) -> int:
    depth: int = 0
    deepest: int = 0
    for match in STRING_OR_BRACKET.finditer(body):
        token: bytes = match[0]
        if token in (b"[", b"{"):
            depth += 1
            deepest = max(deepest, depth)
        elif token in (b"]", b"}"):
            depth -= 1
    return deepest


def _finite(text: str) -> float:
    number: float = float(text)
    if not math.isfinite(number):
        raise ValueError
    return number


def _refuse_constant(_: str) -> NoReturn:
    raise ValueError


def _failure(reason: Reason, *, retryable: bool = False) -> ServiceError:
    return ServiceError(reason, retryable=retryable, counts_for_breaker=True)
