import asyncio
import json
import unittest
from collections.abc import Sequence

from fastapi import FastAPI
from starlette.types import Message, Scope

from product_api.app import create_app
from product_api.contracts import ApiLimits, Product
from fixture import FixtureProductRepository


def body_event(body: bytes = b"", *, more: bool = False) -> Message:
    return {"type": "http.request", "body": body, "more_body": more}


class Request:
    def __init__(
        self, events: Sequence[Message] = (), *, search: bool = False
    ) -> None:
        endpoint: str = "search" if search else "random"
        headers: list[tuple[bytes, bytes]] = []
        if search:
            headers.append((b"content-type", b"application/json"))
        self.scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST" if search else "GET",
            "scheme": "http",
            "path": f"/api/products/{endpoint}",
            "root_path": "",
            "query_string": b"",
            "headers": headers,
        }
        self.events: asyncio.Queue[Message] = asyncio.Queue()
        for event in events:
            self.events.put_nowait(event)
        self.messages: list[Message] = []
        self.receive_count: int = 0
        self.receiving: asyncio.Event = asyncio.Event()

    async def receive(self) -> Message:
        self.receive_count += 1
        self.receiving.set()
        return await self.events.get()

    async def send(self, event: Message) -> None:
        self.messages.append(event)

    async def run(self, app: FastAPI) -> int:
        await app(self.scope, self.receive, self.send)
        return int(self.messages[0]["status"])

    def header(self, name: bytes) -> bytes:
        return dict(self.messages[0]["headers"])[name]

    def result_count(self) -> int:
        return len(json.loads(self.messages[1]["body"])["results"])


class BlockingRepository:
    def __init__(self) -> None:
        self.started: asyncio.Event = asyncio.Event()
        self.cleaned: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()

    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        self.started.set()
        try:
            await self.release.wait()
            return (Product(1, "Sample product", 20, "https://example.com/mug.jpg"),)
        finally:
            self.cleaned.set()

    async def search(self, query: str, *, limit: int) -> tuple[Product, ...]:
        return await self.sample(limit=limit)


class ResourceLimitsTest(unittest.IsolatedAsyncioTestCase):
    async def test_default_rate_bucket_refills_at_ten_per_second(self) -> None:
        now: float = 0.0
        app: FastAPI = create_app(FixtureProductRepository(), clock=lambda: now)
        for request_number in range(1, 21):
            self.assertEqual(
                await Request([body_event()]).run(app), 200,
                f"Initial bucket should admit request {request_number}",
            )

        exhausted: Request = Request()
        self.assertEqual(await exhausted.run(app), 429)
        self.assertEqual(exhausted.header(b"retry-after"), b"1")
        self.assertEqual(exhausted.receive_count, 0)
        now = 0.5
        for refill_number in range(1, 6):
            self.assertEqual(
                await Request([body_event()]).run(app), 200,
                f"Half a second should replenish token {refill_number}",
            )
        self.assertEqual(await Request().run(app), 429)

    async def test_default_slots_reject_ninth_call_then_reopen(self) -> None:
        app: FastAPI = create_app(FixtureProductRepository(), clock=lambda: 0.0)
        occupants: list[Request] = [Request() for _ in range(8)]
        tasks: list[asyncio.Task[int]] = [
            asyncio.create_task(request.run(app)) for request in occupants
        ]
        try:
            await asyncio.wait_for(
                asyncio.gather(
                    *(request.receiving.wait() for request in occupants)
                ),
                timeout=1,
            )
            rejected: Request = Request()
            self.assertEqual(await rejected.run(app), 503)
            self.assertEqual(rejected.header(b"retry-after"), b"1")
            self.assertEqual(rejected.receive_count, 0)

            occupants[0].events.put_nowait(body_event())
            self.assertEqual(await tasks[0], 200)
            for request_number in range(1, 13):
                self.assertEqual(
                    await Request([body_event()]).run(app), 200,
                    f"Slot rejection should preserve token {request_number}",
                )
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def test_default_body_cap_accepts_exactly_4096_bytes(self) -> None:
        app: FastAPI = create_app(FixtureProductRepository())
        valid: bytes = b'{"q":"Kettle"}'
        request: Request = Request(
            [
                body_event(valid, more=True),
                body_event(b" " * (4096 - len(valid))),
            ],
            search=True,
        )
        self.assertEqual(await request.run(app), 200)

    async def test_default_body_cap_stops_reads_at_4097_bytes(self) -> None:
        app: FastAPI = create_app(FixtureProductRepository())
        request: Request = Request(
            [
                body_event(b" " * 4096, more=True),
                body_event(b" ", more=True),
            ],
            search=True,
        )
        self.assertEqual(await request.run(app), 413)
        self.assertEqual(request.receive_count, 2)
        self.assertEqual(request.result_count(), 0)

    async def test_default_caps_bound_random_and_search_results(self) -> None:
        products: tuple[Product, ...] = tuple(
            Product(index, "Kettle", 20, "https://example.com/mug.jpg") for index in range(12)
        )
        app: FastAPI = create_app(FixtureProductRepository(products))
        for search, limit in [(False, 4), (True, 10)]:
            with self.subTest(search=search):
                payload: bytes = b'{"q":"Kettle"}' if search else b""
                request: Request = Request(
                    [body_event(payload)], search=search
                )
                self.assertEqual(await request.run(app), 200)
                self.assertEqual(request.result_count(), limit)

    async def test_incomplete_body_times_out_and_releases_slot(self) -> None:
        app: FastAPI = create_app(
            FixtureProductRepository(),
            limits=ApiLimits(max_in_flight=1, body_timeout_seconds=0.05)
        )
        request: Request = Request([body_event(b"{", more=True)], search=True)
        self.assertEqual(await asyncio.wait_for(request.run(app), 1), 408)
        self.assertEqual(await Request([body_event()]).run(app), 200)

    async def test_repository_timeout_cleans_up_and_releases_slot(self) -> None:
        repository: BlockingRepository = BlockingRepository()
        app: FastAPI = create_app(
            repository,
            ApiLimits(max_in_flight=1, repository_timeout_seconds=0.05),
        )
        request: Request = Request([body_event()])
        self.assertEqual(await asyncio.wait_for(request.run(app), 1), 500)
        self.assertTrue(repository.started.is_set())
        self.assertTrue(repository.cleaned.is_set())
        repository.release.set()
        self.assertEqual(await Request([body_event()]).run(app), 200)
