import asyncio
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from typing import Any, Final

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive

from llm_api.agent import AgentResult, SearchAgent
from llm_api.boundary import (
    CONTEXT_KEY,
    HEALTH_PATH,
    RETRY_AFTER_SECONDS,
    Boundary,
    RequestContext,
    record_failure,
    refusal_headers,
)
from llm_api.errors import ApiError, ClientDisconnected, Reason, ServiceError
from llm_api.limits import Capacity, CircuitBreaker, ClientRateLimiter, TokenBuckets
from llm_api.llm import ClaudeLlm, Llm, OpenAiCompatibleLlm
from llm_api.messages import AnswerTooLarge, Outcome, envelope, public_product
from llm_api.request_body import check_content_headers, parse_query, read_body
from llm_api.request_log import RequestLog
from llm_api.settings import Provider, Settings
from llm_api.text import filter_text
from llm_api.web_api import HttpWebApi, Product, WebApi, product_key

ENDPOINT_PATH: Final[str] = "/api/products/agent-search"
ALLOWED_METHOD: Final[str] = "POST"
SECRET_BYTES: Final[int] = 32
GLOBAL_SLOT: Final[int] = 0
FULL_CATALOG_PAGE: Final[int] = 10
RESULT_REASONS: Final[dict[Outcome, Reason]] = {
    Outcome.FOUND: Reason.OK,
    Outcome.NO_RESULTS: Reason.NO_RESULTS,
    Outcome.IRRELEVANT: Reason.IRRELEVANT,
}


def create_app(
    settings: Settings,
    *,
    llm: Llm | None = None,
    web_api: WebApi | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> ASGIApp:
    def breaker() -> CircuitBreaker:
        return CircuitBreaker(settings.breaker_failures, settings.breaker_seconds, clock)

    if llm is None:
        match settings.provider:
            case Provider.ANTHROPIC:
                llm = ClaudeLlm(settings, breaker())
            case Provider.OPENAI_COMPATIBLE:
                llm = OpenAiCompatibleLlm(settings, breaker())
    service: _Service = _Service(
        settings,
        llm,
        web_api
        or HttpWebApi(
            settings.web_api_base_url,
            settings.web_api_timeout_seconds,
            settings.web_api_connections,
            breaker(),
            retrieval=llm is not None,
        ),
        clock,
    )
    return Boundary(
        _create_routes(service),
        settings,
        ClientRateLimiter(
            settings.client_rate_per_minute,
            settings.client_rate_burst,
            clock,
            secrets.token_bytes(SECRET_BYTES),
        ),
        Capacity(settings.max_open_requests),
        RequestLog(),
    )


class _Service:
    def __init__(
        self, settings: Settings, llm: Llm | None, web_api: WebApi, clock: Callable[[], float]
    ) -> None:
        self._llm: Llm | None = llm
        self._web_api: WebApi = web_api
        self._agent: SearchAgent | None = (
            SearchAgent(llm, web_api, settings) if llm is not None else None
        )
        self._max_results: int = settings.max_results
        self._search_slots: Capacity = Capacity(settings.max_concurrent_searches)
        self._global_limiter: TokenBuckets = TokenBuckets(
            1, settings.global_rate_per_minute, settings.global_rate_burst, clock
        )

    async def search(self, request: Request) -> Response:
        context: RequestContext = _context(request)
        check_content_headers(request.scope["headers"])
        body: bytes = await read_body(request.receive, context.body_deadline)
        original_query: str = parse_query(body)
        query: str = filter_text(original_query)
        if not query:
            raise ApiError(Outcome.IRRELEVANT, Reason.EMPTY_QUERY)
        result: AgentResult = await self._run_search(
            query, original_query, request.receive, context
        )
        try:
            response: Response = _response(
                result.outcome,
                results=[public_product(product) for product in result.products],
                message=result.message,
            )
        except (AnswerTooLarge, ValueError) as error:
            raise ServiceError(Reason.WEB_API_INVALID) from error
        context.stats.reason = RESULT_REASONS[result.outcome]
        return response

    async def close(self) -> None:
        try:
            if self._llm is not None:
                closing: Awaitable[None] | None = self._llm.close()
                if closing is not None:
                    await closing
        finally:
            await self._web_api.close()

    async def _run_search(
        self, query: str, original_query: str, receive: Receive, context: RequestContext
    ) -> AgentResult:
        if not self._search_slots.try_acquire():
            raise _overloaded(Reason.CONCURRENCY)
        try:
            wait: int = self._global_limiter.take(GLOBAL_SLOT)
            if wait:
                raise ApiError(Outcome.RATE_LIMITED, Reason.GLOBAL_RATE, retry_after=wait)
            return await _until_disconnect(
                self._search_catalog_then_agent(query, original_query, context), receive
            )
        finally:
            self._search_slots.release()

    async def _search_catalog_then_agent(
        self, query: str, original_query: str, context: RequestContext
    ) -> AgentResult:
        context.stats.searches += 1
        products: list[Product] = await self._web_api.search((original_query,))
        if self._agent is None:
            outcome = Outcome.FOUND if products else Outcome.NO_RESULTS
            return AgentResult(outcome, products[: self._max_results])

        unique: dict[str, Product] = {}
        for product in products:
            if (key := product_key(product)) is not None:
                unique.setdefault(key, product)
        if len(unique) >= FULL_CATALOG_PAGE:
            return AgentResult(Outcome.FOUND, list(unique.values())[: self._max_results])

        if self._llm is not None and not self._llm.has_free_worker():
            raise _overloaded(Reason.WORKERS)
        return await self._agent.search(
            query, context.stats, context.extend_deadline, initial=tuple(unique.values())
        )


def _create_routes(service: _Service) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await service.close()

    app: FastAPI = FastAPI(
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        debug=False,
        max_body_size=None,
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
        lifespan=lifespan,
        exception_handlers={
            ApiError: _answer_api_error,
            HTTPException: _answer_http_error,
            RequestValidationError: _answer_invalid_request,
            ClientDisconnected: _answer_nobody,
            Exception: _answer_unexpected_error,
        },
    )

    @app.post(ENDPOINT_PATH)
    async def agent_search(request: Request) -> Response:
        return await service.search(request)

    @app.get(HEALTH_PATH)
    async def health(request: Request) -> Response:
        _context(request).stats.reason = Reason.OK
        return Response(b'{"status":"ok"}')

    return app


async def _until_disconnect[Result](
    work: Coroutine[Any, Any, Result], receive: Receive
) -> Result:
    worker: asyncio.Task[Result] = asyncio.create_task(work)
    watcher: asyncio.Task[None] = asyncio.create_task(_disconnected(receive))
    try:
        await asyncio.wait({worker, watcher}, return_when=asyncio.FIRST_COMPLETED)
        if worker.done():
            return worker.result()
        watcher.result()
        raise ClientDisconnected
    finally:
        worker.cancel()
        watcher.cancel()
        await asyncio.gather(worker, watcher, return_exceptions=True)


async def _disconnected(receive: Receive) -> None:
    message: Message = await receive()
    while message["type"] != "http.disconnect":
        message = await receive()


async def _answer_api_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, ApiError)
    record_failure(_context(request).stats, error)
    return _response(error.outcome, refusal_headers(error))


async def _answer_http_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)
    refusal: ApiError
    match error.status_code:
        case 404:
            refusal = ApiError(Outcome.UNKNOWN_PATH, Reason.PATH)
        case 405:
            refusal = ApiError(
                Outcome.METHOD_NOT_ALLOWED,
                Reason.METHOD,
                allow="GET" if request.scope["path"] == HEALTH_PATH else ALLOWED_METHOD,
            )
        case _:
            refusal = ApiError(Outcome.SERVER_ERROR, Reason.INTERNAL)
    return await _answer_api_error(request, refusal)


async def _answer_invalid_request(request: Request, _: Exception) -> Response:
    refusal: ApiError = ApiError(Outcome.INVALID_REQUEST, Reason.INVALID_REQUEST)
    return await _answer_api_error(request, refusal)


async def _answer_nobody(request: Request, _: Exception) -> None:
    _context(request).stats.reason = Reason.DISCONNECTED


async def _answer_unexpected_error(request: Request, error: Exception) -> Response:
    record_failure(_context(request).stats, error)
    return _response(Outcome.SERVER_ERROR)


def _context(request: Request) -> RequestContext:
    context: RequestContext = request.scope[CONTEXT_KEY]
    return context


def _response(
    outcome: Outcome,
    headers: dict[str, str] | None = None,
    results: Sequence[Product] = (),
    message: str = "",
) -> Response:
    return Response(envelope(outcome, results, message), outcome.status, headers)


def _overloaded(reason: Reason) -> ApiError:
    return ApiError(Outcome.OVERLOADED, reason, retry_after=RETRY_AFTER_SECONDS)
