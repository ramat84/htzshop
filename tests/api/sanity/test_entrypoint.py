import asyncio
import json
import unittest
from typing import cast

from fastapi import FastAPI
from product_api.app import app


class EntrypointTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_app_serves_synthetic_products(self) -> None:
        self.assertIsInstance(app, FastAPI)
        sent: list[dict[str, object]] = []
        request_sent: bool = False
        response_finished: asyncio.Event = asyncio.Event()

        async def receive() -> dict[str, object]:
            nonlocal request_sent
            if not request_sent:
                request_sent = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await response_finished.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, object]) -> None:
            sent.append(message)
            if message["type"] == "http.response.body":
                response_finished.set()

        await app(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/products/random",
                "headers": [],
                "query_string": b"",
            },
            receive,
            send,
        )
        self.assertEqual(sent[0]["status"], 200)
        body: bytes = cast(bytes, sent[1]["body"])
        payload: dict[str, object] = json.loads(body)
        products: list[dict[str, object]] = cast(
            list[dict[str, object]], payload["results"]
        )
        self.assertEqual(len(products), 4)
        self.assertTrue(all(row["id"] in range(1, 7) for row in products))
