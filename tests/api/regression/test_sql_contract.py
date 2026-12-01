import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from product_api.mariadb_repository import MariaDbProductRepository
from product_api.settings import DatabaseSettings


class SqlContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_query_and_limit_are_bound_to_a_prepared_statement(self) -> None:
        with patch("product_api.mariadb_repository.MySQLConnection") as connect:
            connection = connect.return_value
            connection.connect = AsyncMock()
            connection.close = AsyncMock()
            connection.shutdown = AsyncMock()
            cursor = AsyncMock()
            cursor.fetchall.return_value = []
            connection.cursor = AsyncMock(return_value=cursor)
            repository = MariaDbProductRepository(DatabaseSettings())

            self.assertEqual(await repository.search("  קפה   Kettle Kettle", limit=7), ())

        connection.cursor.assert_awaited_once_with(prepared=True)
        statement, arguments = cursor.execute.await_args.args
        self.assertEqual(statement.count("%s"), 3)
        self.assertIn("JSON_TABLE", statement)
        self.assertIn("LOCATE", statement)
        self.assertNotIn("Kettle", statement)
        self.assertEqual(arguments, ('["קפה", "Kettle"]', "קפה Kettle Kettle", 7))
        connection.close.assert_awaited_once()
        connection.shutdown.assert_not_awaited()

    async def test_cancelled_read_shuts_down_connection(self) -> None:
        with patch("product_api.mariadb_repository.MySQLConnection") as connect:
            connection = connect.return_value
            connection.connect = AsyncMock()
            connection.close = AsyncMock()
            connection.shutdown = AsyncMock()
            cursor = AsyncMock()
            cursor.fetchall.side_effect = asyncio.CancelledError
            connection.cursor = AsyncMock(return_value=cursor)
            repository = MariaDbProductRepository(DatabaseSettings())

            with self.assertRaises(asyncio.CancelledError):
                await repository.check_health()

        connection.shutdown.assert_awaited_once()
        connection.close.assert_not_awaited()
