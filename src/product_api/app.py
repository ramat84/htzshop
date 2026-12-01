import logging
import time
from collections.abc import Awaitable, Callable
from functools import partial

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .contracts import (
    ApiLimits,
    ApiRejection,
    ClientDisconnected,
    Product,
    api_response,
    validate_products,
)
from .mariadb_repository import MariaDbProductRepository
from .query import decode_query, filter_query
from .repository import ProductRepository
from .request_guard import RepositoryTimeout, RequestGuard
from .settings import load_settings


LOGGER: logging.Logger = logging.getLogger(__name__)


def create_app(
    repository: ProductRepository | None = None,
    limits: ApiLimits | None = None,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    settings: ApiLimits = ApiLimits() if limits is None else limits
    catalog: ProductRepository
    health_lookup: Callable[[], Awaitable[object]]
    if repository is None:
        database: MariaDbProductRepository = MariaDbProductRepository(
            load_settings(),
            repository_timeout_seconds=settings.repository_timeout_seconds,
        )
        catalog = database
        health_lookup = database.check_health
    else:
        catalog = repository
        health_lookup = partial(repository.sample, limit=1)
    guard: RequestGuard = RequestGuard(settings, clock)
    application: FastAPI = FastAPI(
        redirect_slashes=False,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )

    async def handle_lookup(request: Request, *, search: bool) -> JSONResponse:
        route: str = "search" if search else "random"
        try:
            async with guard.admission():
                try:
                    body: bytes = await guard.read_body(request, search=search)
                    lookup: Callable[[], Awaitable[tuple[Product, ...]]]
                    if search:
                        query: str = filter_query(
                            decode_query(
                                body, max_chars=settings.max_query_chars
                            )
                        )
                        if not query.strip(" "):
                            return api_response(404)
                        limit: int = settings.search_limit
                        lookup = partial(catalog.search, query, limit=limit)
                    else:
                        limit = settings.random_limit
                        lookup = partial(catalog.sample, limit=limit)
                    products: tuple[Product, ...] = await guard.run_lookup(
                        request, lookup
                    )
                    validate_products(products, limit=limit)
                    if products:
                        include_metadata: bool = (
                            search
                            and request.headers.getlist("x-htzshop-retrieval") == ["1"]
                        )
                        return api_response(
                            200, products, include_metadata=include_metadata
                        )
                    return api_response(404)
                except ApiRejection as rejection:
                    return api_response(
                        rejection.status_code,
                        retry_after=rejection.retry_after,
                    )
                except ClientDisconnected:
                    return api_response(408)
                except Exception as error:
                    category: str = (
                        "repository_timeout"
                        if isinstance(error, RepositoryTimeout)
                        else "lookup_failure"
                    )
                    LOGGER.error(
                        "product_api route=%s category=%s", route, category
                    )
                    return api_response(500)
        except ApiRejection as rejection:
            return api_response(
                rejection.status_code, retry_after=rejection.retry_after
            )

    @application.get("/api/products/random")
    async def random_products(request: Request) -> JSONResponse:
        return await handle_lookup(request, search=False)

    @application.post("/api/products/search")
    async def search_products(request: Request) -> JSONResponse:
        return await handle_lookup(request, search=True)

    @application.get("/healthz")
    async def health(request: Request) -> JSONResponse:
        headers: dict[str, str] = {"Cache-Control": "no-store"}
        try:
            async with guard.capacity():
                await guard.read_body(request, search=False)
                await guard.run_lookup(request, health_lookup)
        except Exception:
            return JSONResponse({"status": "unavailable"}, 503, headers=headers)
        return JSONResponse({"status": "ok"}, headers=headers)

    return application


app: FastAPI = create_app()
