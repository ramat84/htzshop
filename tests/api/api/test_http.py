import asyncio
import json
import unittest
from collections.abc import Awaitable, Callable, Iterable

from product_api.app import create_app
from product_api.contracts import ApiLimits, Product
from fixture import FixtureProductRepository

SEARCH = "/api/products/search"
RANDOM = "/api/products/random"
JSON_HEADERS = ((b"content-type", b"application/json"),)
IMAGE_URL = "https://example.com/mug.jpg"
PRODUCT = Product(1, "Synthetic Kettle", 20, IMAGE_URL)
STATUS_TEXT = {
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
type Event = dict[str, object]
type Receive = Callable[[], Awaitable[Event]]


class Request:
    def __init__(self, events: Iterable[Event] = ()) -> None:
        self.events: asyncio.Queue[Event] = asyncio.Queue()
        for event in events:
            self.events.put_nowait(event)
        self.reads = 0

    async def receive(self) -> Event:
        self.reads += 1
        return await self.events.get()


def body_event(body: bytes = b"", *, more: bool = False) -> Event:
    return {"type": "http.request", "body": body, "more_body": more}


def query(value: str | list[str]) -> bytes:
    return json.dumps({"q": value}, ensure_ascii=False).encode("utf-8")


class Repository:
    def __init__(self, products: tuple[Product, ...] = (PRODUCT,)) -> None:
        self.products = products
        self.calls: list[tuple[str, str | None, int]] = []

    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        self.calls.append(("sample", None, limit))
        return self.products

    async def search(self, query: str, *, limit: int) -> tuple[Product, ...]:
        self.calls.append(("search", query, limit))
        return self.products


class FailingRepository(Repository):
    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        raise ValueError("synthetic private diagnostic")

    async def search(self, query: str, *, limit: int) -> tuple[Product, ...]:
        return await self.sample(limit=limit)


class WaitingRepository(Repository):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.released = asyncio.Event()
        self.cleaned = asyncio.Event()

    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        if self.started.is_set():
            return self.products
        self.started.set()
        try:
            await self.released.wait()
            return self.products
        finally:
            self.cleaned.set()


class HttpContractTests(unittest.IsolatedAsyncioTestCase):
    async def call(
        self,
        app: Callable[..., Awaitable[None]],
        *,
        method: str = "GET",
        path: str = RANDOM,
        headers: tuple[tuple[bytes, bytes], ...] = (),
        receive: Receive | None = None,
        body: bytes = b"",
    ) -> tuple[int, dict[bytes, bytes], object]:
        sent: list[Event] = []

        async def send(event: Event) -> None:
            sent.append(event)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "root_path": "",
            "headers": list(headers),
        }
        receiver = receive or Request((body_event(body),)).receive
        await asyncio.wait_for(app(scope, receiver, send), timeout=2)
        self.assertEqual([event["type"] for event in sent], [
            "http.response.start", "http.response.body",
        ])
        return sent[0]["status"], dict(sent[0]["headers"]), json.loads(sent[1]["body"])

    async def search(
        self,
        app: Callable[..., Awaitable[None]],
        body: bytes = b"",
        *,
        headers: tuple[tuple[bytes, bytes], ...] = JSON_HEADERS,
        receive: Receive | None = None,
    ) -> tuple[int, dict[bytes, bytes], object]:
        return await self.call(
            app, method="POST", path=SEARCH, headers=headers, receive=receive, body=body,
        )

    async def test_retrieval_header_adds_only_bounded_search_metadata(self) -> None:
        product: Product = Product(
            21, "Catalog kettle", 31, IMAGE_URL,
            description="ש" * 201,
            attributes="א" * 161,
            brand="b" * 61,
            category="c" * 61,
            subcategory="s" * 61,
        )
        app = create_app(Repository((product,)))
        retrieval = ((b"x-htzshop-retrieval", b"1"),)
        result = await self.search(app, query("Kettle"), headers=JSON_HEADERS + retrieval)
        status, headers, payload = result
        self.assertEqual(status, 200, payload)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["results"], [{
            "id": 21, "name": "Catalog kettle", "price": 31, "image_url": IMAGE_URL,
            "description": "ש" * 200,
            "attributes": "א" * 160,
            "brand": "b" * 60, "category": "c" * 60, "subcategory": "s" * 60,
        }])
        self.assert_envelope(await self.call(app, headers=retrieval), 200)
        self.assert_envelope(
            await self.search(app, query("Kettle"), headers=JSON_HEADERS + retrieval * 2),
            200,
        )

    def assert_envelope(
        self,
        response: tuple[int, dict[bytes, bytes], object],
        status: int,
        *,
        retry_after: bytes | None = None,
    ) -> list[dict[str, str]]:
        actual_status, headers, payload = response
        self.assertEqual(actual_status, status, payload)
        self.assertEqual(headers.get(b"content-type"), b"application/json")
        self.assertEqual(headers.get(b"cache-control"), b"no-store")
        self.assertEqual(headers.get(b"retry-after"), retry_after)
        self.assertIsInstance(payload, dict)
        self.assertEqual(set(payload), {"status_code", "status_text", "results"})
        self.assertIs(type(payload["status_code"]), int)
        self.assertEqual(payload["status_code"], status)
        self.assertEqual(payload["status_text"], STATUS_TEXT[status])
        results = payload["results"]
        self.assertIsInstance(results, list)
        if status == 200:
            self.assertTrue(results)
        else:
            self.assertEqual(results, [])
        for result in results:
            self.assertIsInstance(result, dict)
            self.assertEqual(set(result), {"id", "name", "price", "image_url"})
            self.assertIs(type(result["id"]), int)
            self.assertIs(type(result["price"]), int)
            self.assertIsInstance(result["image_url"], str)
            self.assertIsInstance(result["name"], str)
        return results

    async def test_random_returns_four_distinct_fixture_records(self) -> None:
        expected = {
            1: "קומקום Kettle Teal 2",
            2: "קומקום Kettle Coral 3",
            3: "Aurora Vacuum 4",
            4: "מנורת Atlas",
            5: "Élan Travel Mug",
            6: "Orbit Mixing Bowl",
        }
        results = self.assert_envelope(await self.call(create_app(FixtureProductRepository())), 200)
        self.assertEqual(len(results), 4)
        self.assertEqual(len({row["id"] for row in results}), 4)
        for row in results:
            self.assertEqual(row["name"], expected[row["id"]])

    async def test_random_empty_fixture_returns_404(self) -> None:
        app = create_app(FixtureProductRepository(()))
        self.assert_envelope(await self.call(app), 404)

    async def test_random_single_product_returns_available_record(self) -> None:
        app = create_app(FixtureProductRepository((PRODUCT,)))
        results = self.assert_envelope(await self.call(app), 200)
        self.assertEqual(results, [{"id": PRODUCT.id, "name": PRODUCT.name, "price": 20, "image_url": IMAGE_URL}])

    async def test_search_filter_preserves_letters_ascii_digits_and_spaces(self) -> None:
        repository = Repository()
        response = await self.search(
            create_app(repository), query("  קומקום kE!t\ttle Éé ٣²３2 😀界  "),
        )
        self.assert_envelope(response, 200)
        self.assertEqual(repository.calls, [("search", "  קומקום kEttle Ée 2 界  ", 10)])

    async def test_multilingual_fixture_search_matches_every_term_and_orders_ids(self) -> None:
        results = self.assert_envelope(
            await self.search(create_app(FixtureProductRepository()), query(" קומקום  KET!tle ")), 200,
        )
        self.assertEqual(results, [
            {"id": 1, "name": "קומקום Kettle Teal 2", "price": 129,
             "image_url": "https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle"},
            {"id": 2, "name": "קומקום Kettle Coral 3", "price": 139,
             "image_url": "https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle"},
        ])

    async def test_fixture_search_is_capped_at_ten_matches(self) -> None:
        products = tuple(
            Product(index, "Synthetic Kettle", 20, IMAGE_URL)
            for index in reversed(range(12))
        )
        app = create_app(FixtureProductRepository(products))
        results = self.assert_envelope(await self.search(app, query("ettle")), 200)
        self.assertEqual([row["id"] for row in results], [
            index for index in range(10)
        ])

    async def test_unmatched_search_returns_404(self) -> None:
        self.assert_envelope(await self.search(create_app(FixtureProductRepository()), query("Kettle Atlas")), 404)

    async def test_empty_filtered_search_returns_404_without_repository_call(self) -> None:
        for value in ("", "  ", "!😀\t!", " ! 😀 ٣ "):
            with self.subTest(value=value):
                repository = Repository()
                self.assert_envelope(await self.search(create_app(repository), query(value)), 404)
                self.assertEqual(repository.calls, [])

    async def test_wrong_paths_and_methods_use_framework_errors(self) -> None:
        app = create_app(FixtureProductRepository())
        for method, path, status in (
            ("GET", RANDOM + "/", 404), ("POST", SEARCH + "/", 404),
            ("GET", SEARCH, 405), ("POST", RANDOM, 405),
            ("GET", "/docs", 404), ("GET", "/redoc", 404),
            ("GET", "/openapi.json", 404),
        ):
            with self.subTest(method=method, path=path):
                actual, headers, _ = await self.call(app, method=method, path=path)
                self.assertEqual(actual, status)
                self.assertNotIn(b"location", headers)

    async def test_invalid_search_bodies_return_400_without_repository_call(self) -> None:
        bodies = (
            b"", b"{", b'{"q":"\xff"}', b'{"q":"\\ud800"}', b"[]", b"null", b"3",
            b"{}", b'{"q":null}', b'{"q":2}', b'{"q":false}', b'{"q":["mug", 2]}',
            b'{"q":[["mug"]]}',
            b'{"q":{"nested":"x"}}', b'{"q":NaN}', b'{"q":Infinity}',
            b'{"q":"x","q":"y"}', b'{"q":"x","extra":true}',
        )
        for body in bodies:
            with self.subTest(body=body):
                repository = Repository()
                self.assert_envelope(await self.search(create_app(repository), body), 400)
                self.assertEqual(repository.calls, [])

    async def test_search_array_joins_filtered_terms_for_a_single_lookup(self) -> None:
        repository = Repository()
        body = query(["קומקום!", "KET!tle", "42"])
        self.assert_envelope(
            await self.search(create_app(repository), body), 200
        )
        self.assertEqual(repository.calls, [("search", "קומקום KETtle 42", 10)])

    async def test_search_array_enforces_term_count_and_length(self) -> None:
        repository = Repository()
        app = create_app(repository)
        for terms, status in (
            (["x"] * 20, 200),
            (["x"] * 21, 422),
            (["x", "a" * 256], 200),
            (["x", "a" * 257], 422),
        ):
            with self.subTest(status=status, count=len(terms)):
                body = query(terms)
                self.assert_envelope(await self.search(app, body), status)
        self.assertEqual(repository.calls, [
            ("search", " ".join(["x"] * 20), 10),
            ("search", "x " + "a" * 256, 10),
        ])

    async def test_empty_search_arrays_do_not_call_the_repository(self) -> None:
        repository = Repository()
        app = create_app(repository)
        for terms in ([], ["", " ! ", "😀"]):
            with self.subTest(terms=terms):
                body = query(terms)
                self.assert_envelope(await self.search(app, body), 404)
        self.assertEqual(repository.calls, [])

    async def test_search_query_length_counts_decoded_unicode_before_filtering(self) -> None:
        repository = Repository()
        app = create_app(repository)
        self.assert_envelope(await self.search(app, query("界" * 256)), 200)
        self.assert_envelope(await self.search(app, query("界" * 256 + "!")), 422)
        self.assertEqual(repository.calls, [("search", "界" * 256, 10)])

    async def test_valid_search_headers_accept_case_quotes_and_whitespace(self) -> None:
        body = query("Kettle")
        headers = (
            (b"content-type", b'APPLICATION/JSON; Charset = "UTF-8" '),
            (b"content-encoding", b"Identity"),
            (b"content-length", f"00{len(body)}".encode("ascii")),
        )
        self.assert_envelope(await self.search(create_app(FixtureProductRepository()), body, headers=headers), 200)

    async def test_unsupported_media_and_encoding_return_415_before_reading(self) -> None:
        for headers in (
            (),
            ((b"content-type", b"text/plain"),),
            ((b"content-type", b"application/json; charset=latin1"),),
            ((b"content-type", b"application/json; profile=test"),),
            ((b"content-type", b"application/json; charset=utf-8; charset=utf-8"),),
            JSON_HEADERS + JSON_HEADERS,
            JSON_HEADERS + ((b"content-encoding", b"gzip"),),
            JSON_HEADERS + ((b"content-encoding", b"identity"),) * 2,
        ):
            with self.subTest(headers=headers):
                request = Request()
                response = await self.search(create_app(FixtureProductRepository()), headers=headers, receive=request.receive)
                self.assert_envelope(response, 415)
                self.assertEqual(request.reads, 0)

    async def test_malformed_declared_lengths_return_400_before_reading(self) -> None:
        for length_headers in (
            ((b"content-length", b""),),
            ((b"content-length", b"-1"),),
            ((b"content-length", b"+1"),),
            ((b"content-length", "１".encode("utf-8")),),
            ((b"content-length", b"1, 1"),),
            ((b"content-length", b"1"),) * 2,
        ):
            with self.subTest(length_headers=length_headers):
                request = Request()
                response = await self.search(
                    create_app(FixtureProductRepository()), headers=JSON_HEADERS + length_headers, receive=request.receive,
                )
                self.assert_envelope(response, 400)
                self.assertEqual(request.reads, 0)

    async def test_search_length_mismatch_returns_400(self) -> None:
        body = query("Kettle")
        for declared in (len(body) - 1, len(body) + 1):
            with self.subTest(declared=declared):
                headers = JSON_HEADERS + ((b"content-length", str(declared).encode("ascii")),)
                self.assert_envelope(await self.search(create_app(FixtureProductRepository()), body, headers=headers), 400)

    async def test_random_rejects_nonempty_body_with_or_without_length(self) -> None:
        for headers in ((), ((b"content-length", b"1"),)):
            with self.subTest(headers=headers):
                self.assert_envelope(await self.call(create_app(FixtureProductRepository()), headers=headers, body=b"x"), 400)

    async def test_search_accepts_default_body_cap_in_multiple_chunks(self) -> None:
        body = query("Kettle").ljust(4096)
        request = Request((body_event(body[:2000], more=True), body_event(body[2000:])))
        self.assert_envelope(await self.search(create_app(FixtureProductRepository()), receive=request.receive), 200)

    async def test_search_rejects_declared_oversize_before_reading(self) -> None:
        for length in (b"4097", b"9" * 4400):
            with self.subTest(header_digits=len(length)):
                request = Request()
                response = await self.search(
                    create_app(FixtureProductRepository()), headers=JSON_HEADERS + ((b"content-length", length),),
                    receive=request.receive,
                )
                self.assert_envelope(response, 413)
                self.assertEqual(request.reads, 0)

    async def test_search_rejects_measured_oversize_without_draining_body(self) -> None:
        request = Request((body_event(b" " * 4096, more=True), body_event(b" ", more=True)))
        self.assert_envelope(await self.search(create_app(FixtureProductRepository()), receive=request.receive), 413)
        self.assertEqual(request.reads, 2)

    async def test_repository_exceptions_return_generic_500_on_both_routes(self) -> None:
        app = create_app(FailingRepository())
        for route in (RANDOM, SEARCH):
            with self.subTest(route=route), self.assertLogs(level="ERROR") as logs:
                if route == RANDOM:
                    response = await self.call(app)
                else:
                    response = await self.search(app, query("Kettle"))
                self.assert_envelope(response, 500)
            self.assertNotIn("synthetic private diagnostic", "\n".join(logs.output))

    async def test_invalid_repository_results_return_generic_500(self) -> None:
        outcomes = (
            [PRODUCT], (object(),), (PRODUCT,) * 2, (Product("1", "Kettle", 20, IMAGE_URL),),
            (Product(1, "Kettle", True, IMAGE_URL),),
            (Product(1, "Kettle", 20, ""),), (Product(1, " ", 20, IMAGE_URL),),
            (Product(1, "x" * 201, 20, IMAGE_URL),), (Product(1, "\ud800", 20, IMAGE_URL),),
            tuple(Product(index, "Kettle", 20, IMAGE_URL) for index in range(5)),
        )
        for products in outcomes:
            with self.subTest(products=products), self.assertLogs(level="ERROR"):
                response = await self.call(create_app(Repository(products)))
                self.assert_envelope(response, 500)

    async def test_first_body_event_timeout_releases_capacity(self) -> None:
        app = create_app(FixtureProductRepository(), limits=ApiLimits(max_in_flight=1, body_timeout_seconds=0.02))
        self.assert_envelope(await self.call(app, receive=Request().receive), 408)
        self.assert_envelope(await self.call(app), 200)

    async def test_incomplete_search_body_timeout_releases_capacity(self) -> None:
        app = create_app(FixtureProductRepository(), limits=ApiLimits(max_in_flight=1, body_timeout_seconds=0.02))
        request = Request((body_event(b"{", more=True),))
        self.assert_envelope(await self.search(app, receive=request.receive), 408)
        self.assert_envelope(await self.search(app, query("Kettle")), 200)

    async def test_repository_timeout_awaits_cleanup_and_releases_capacity(self) -> None:
        repository = WaitingRepository()
        app = create_app(
            repository, ApiLimits(max_in_flight=1, repository_timeout_seconds=0.02),
        )
        with self.assertLogs(level="ERROR"):
            self.assert_envelope(await self.call(app), 500)
        self.assertTrue(repository.cleaned.is_set())
        self.assert_envelope(await self.call(app), 200)

    async def test_body_disconnect_releases_capacity_without_lookup(self) -> None:
        repository = Repository()
        app = create_app(repository, ApiLimits(max_in_flight=1))
        request = Request((body_event(b"{", more=True), {"type": "http.disconnect"}))
        with self.assertNoLogs(level="ERROR"):
            self.assert_envelope(await self.search(app, receive=request.receive), 408)
        self.assertEqual(repository.calls, [])
        self.assert_envelope(await self.call(app), 200)

    async def test_lookup_disconnect_awaits_cleanup_and_releases_capacity(self) -> None:
        repository = WaitingRepository()
        app = create_app(repository, ApiLimits(max_in_flight=1))
        request = Request((body_event(),))

        async def receive() -> Event:
            if request.reads == 0:
                return await request.receive()
            await repository.started.wait()
            return {"type": "http.disconnect"}

        with self.assertNoLogs(level="ERROR"):
            self.assert_envelope(await self.call(app, receive=receive), 408)
        self.assertTrue(repository.cleaned.is_set())
        self.assert_envelope(await self.call(app), 200)

    async def test_request_cancellation_awaits_lookup_cleanup_and_releases_capacity(self) -> None:
        repository = WaitingRepository()
        app = create_app(repository, ApiLimits(max_in_flight=1))
        call = asyncio.create_task(self.call(app))
        try:
            await asyncio.wait_for(repository.started.wait(), timeout=1)
        finally:
            call.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await call
        self.assertTrue(repository.cleaned.is_set())
        self.assert_envelope(await self.call(app), 200)

    async def test_full_slot_returns_503_without_consuming_rate_token(self) -> None:
        repository = WaitingRepository()
        app = create_app(
            repository, ApiLimits(max_in_flight=1, rate_capacity=2), clock=lambda: 0.0,
        )
        first = asyncio.create_task(self.call(app))
        try:
            await asyncio.wait_for(repository.started.wait(), timeout=1)
            self.assert_envelope(await self.call(app), 503, retry_after=b"1")
        finally:
            repository.released.set()
            self.assert_envelope(await first, 200)
        self.assert_envelope(await self.call(app), 200)

    async def test_rate_limit_precedes_slot_limit_when_both_are_exhausted(self) -> None:
        repository = WaitingRepository()
        app = create_app(
            repository, ApiLimits(max_in_flight=1, rate_capacity=1), clock=lambda: 0.0,
        )
        first = asyncio.create_task(self.call(app))
        try:
            await asyncio.wait_for(repository.started.wait(), timeout=1)
            self.assert_envelope(await self.call(app), 429, retry_after=b"1")
        finally:
            repository.released.set()
            self.assert_envelope(await first, 200)

    async def test_invalid_request_spends_token_and_rate_budget_refills(self) -> None:
        now = 0.0
        app = create_app(
            FixtureProductRepository(),
            limits=ApiLimits(rate_capacity=1, rate_per_second=0.25),
            clock=lambda: now,
        )
        self.assert_envelope(await self.search(app), 400)
        request = Request()
        self.assert_envelope(await self.call(app, receive=request.receive), 429, retry_after=b"4")
        self.assertEqual(request.reads, 0)
        now = 1.25
        self.assert_envelope(await self.call(app), 429, retry_after=b"3")
        now = 4.0
        self.assert_envelope(await self.call(app), 200)

    async def test_disconnect_takes_priority_over_ready_lookup_result(self) -> None:
        repository = Repository()
        app = create_app(repository, ApiLimits(max_in_flight=1))
        request = Request((body_event(), {"type": "http.disconnect"}))
        self.assert_envelope(await self.call(app, receive=request.receive), 408)
        self.assert_envelope(await self.call(app), 200)

    async def test_body_cancellation_releases_capacity(self) -> None:
        repository = Repository()
        app = create_app(repository, ApiLimits(max_in_flight=1))
        blocked = asyncio.Event()

        async def receive() -> Event:
            blocked.set()
            return await Request().receive()

        call = asyncio.create_task(self.search(app, receive=receive))
        try:
            await asyncio.wait_for(blocked.wait(), timeout=1)
        finally:
            call.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await call
        self.assertEqual(repository.calls, [])
        self.assert_envelope(await self.search(app, query("Kettle")), 200)

    async def test_unexpected_receive_exception_returns_generic_500(self) -> None:
        app = create_app(FixtureProductRepository(), limits=ApiLimits(max_in_flight=1))

        async def receive() -> Event:
            raise RuntimeError("synthetic private diagnostic")

        with self.assertLogs(level="ERROR") as logs:
            self.assert_envelope(await self.call(app, receive=receive), 500)
        self.assertNotIn("synthetic private diagnostic", "\n".join(logs.output))
        self.assert_envelope(await self.call(app), 200)
