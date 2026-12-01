import math
from dataclasses import dataclass

from fastapi.responses import JSONResponse


STATUS_TEXT: dict[int, str] = {
    200: "Found. Products matched the request.",
    400: "Bad Request. Check the request body or headers.",
    404: "Not Found. No products matched the request.",
    408: "Request Timeout. The request body did not finish in time.",
    413: "Content Too Large. The request body exceeds the size limit.",
    415: "Unsupported Media Type. Send UTF-8 JSON.",
    422: "Unprocessable Content. The search query is too long.",
    429: "Too Many Requests. Wait before trying again.",
    500: "Server error. Product lookup could not be completed.",
    503: "Service Unavailable. Try again shortly.",
}


@dataclass(frozen=True)
class Product:
    id: int
    name: str
    price: int
    image_url: str
    description: str = ""
    brand: str = ""
    category: str = ""
    subcategory: str = ""
    attributes: str = ""


@dataclass(frozen=True)
class ApiLimits:
    max_body_bytes: int = 4096
    max_query_chars: int = 256
    random_limit: int = 4
    search_limit: int = 10
    max_in_flight: int = 8
    rate_capacity: int = 20
    rate_per_second: float = 10.0
    body_timeout_seconds: float = 2.0
    repository_timeout_seconds: float = 0.5

    def __post_init__(self) -> None:
        bounds: tuple[int, ...] = (
            self.max_body_bytes,
            self.max_query_chars,
            self.random_limit,
            self.search_limit,
            self.max_in_flight,
            self.rate_capacity,
        )
        if any(type(bound) is not int or bound <= 0 for bound in bounds):
            raise ValueError("API bounds must be positive integers")
        if self.random_limit > 4 or self.search_limit > 10:
            raise ValueError("Result caps exceed the API maximum")
        timings: tuple[float, ...] = (
            self.rate_per_second,
            self.body_timeout_seconds,
            self.repository_timeout_seconds,
        )
        if any(
            type(value) not in (int, float)
            or value <= 0
            or not math.isfinite(value)
            for value in timings
        ):
            raise ValueError("Timings and rates must be finite and positive")


class ApiRejection(Exception):
    def __init__(
        self, status_code: int, retry_after: int | None = None
    ) -> None:
        super().__init__(status_code)
        self.status_code: int = status_code
        self.retry_after: int | None = retry_after


class ClientDisconnected(Exception):
    pass


def validate_products(
    products: tuple[Product, ...], *, limit: int | None = None
) -> None:
    if not isinstance(products, tuple):
        raise ValueError("Products must be a tuple")
    if limit is not None and len(products) > limit:
        raise ValueError("Product count exceeds the requested limit")
    seen_ids: set[int] = set()
    product: Product
    for product in products:
        if not isinstance(product, Product):
            raise ValueError("Invalid product type")
        if type(product.id) is not int:
            raise ValueError("Invalid product ID")
        if product.id in seen_ids:
            raise ValueError("Duplicate product ID")
        if (
            not isinstance(product.name, str)
            or not 1 <= len(product.name) <= 200
            or not product.name.strip()
        ):
            raise ValueError("Invalid product name")
        product.name.encode("utf-8")
        if type(product.price) is not int:
            raise ValueError("Invalid product price")
        if (
            not isinstance(product.image_url, str)
            or not 1 <= len(product.image_url) <= 2048
            or not product.image_url.strip()
        ):
            raise ValueError("Invalid product image URL")
        product.image_url.encode("utf-8")
        seen_ids.add(product.id)


def api_response(
    status_code: int,
    results: tuple[Product, ...] = (),
    *,
    retry_after: int | None = None,
    include_metadata: bool = False,
) -> JSONResponse:
    headers: dict[str, str] = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    results_payload: list[dict[str, str | int]] = []
    for product in results:
        payload: dict[str, str | int] = {
            "id": product.id,
            "name": product.name,
            "price": product.price,
            "image_url": product.image_url,
        }
        if include_metadata:
            payload.update(
                description=product.description[:200],
                brand=product.brand[:60],
                category=product.category[:60],
                subcategory=product.subcategory[:60],
                attributes=product.attributes[:160],
            )
        results_payload.append(payload)
    return JSONResponse(
        {
            "status_code": status_code,
            "status_text": STATUS_TEXT[status_code],
            "results": results_payload,
        },
        status_code=status_code,
        headers=headers,
    )
