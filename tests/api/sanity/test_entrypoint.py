import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from product_api.app import app


class EntrypointTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_app_checks_real_table_with_database_repository(self) -> None:
        self.assertIsInstance(app, FastAPI)
        for error, status, response in (
            (None, 200, {"status": "ok"}),
            (ConnectionError("private backend details"), 503, {"status": "unavailable"}),
        ):
            with self.subTest(status=status):
                sent: list[dict[str, object]] = []
                request: asyncio.Queue[dict[str, object]] = asyncio.Queue()
                request.put_nowait({"type": "http.request", "body": b"", "more_body": False})

                async def send(message: dict[str, object]) -> None:
                    sent.append(message)

                with patch("product_api.mariadb_repository.MySQLConnection") as driver:
                    connection = driver.return_value
                    connection.connect = AsyncMock(side_effect=error)
                    connection.close = AsyncMock()
                    connection.shutdown = AsyncMock()
                    cursor = AsyncMock()
                    cursor.fetchall.return_value = []
                    connection.cursor = AsyncMock(return_value=cursor)
                    await app(
                        {
                            "type": "http", "method": "GET", "path": "/healthz",
                            "headers": [], "query_string": b"",
                        },
                        request.get, send,
                    )
                    self.assertEqual(driver.call_args.kwargs["database"], "htzshop")
                    connection.connect.assert_awaited_once()
                    if error is None:
                        connection.close.assert_awaited_once()
                        connection.shutdown.assert_not_awaited()
                        connection.cursor.assert_awaited_once_with(prepared=True)
                        cursor.execute.assert_awaited_with("SELECT id FROM products LIMIT 1", ())
                    else:
                        connection.close.assert_not_awaited()
                        connection.shutdown.assert_awaited_once()
                        cursor.execute.assert_not_awaited()

                self.assertEqual(sent[0]["status"], status)
                self.assertEqual(json.loads(sent[1]["body"]), response)
