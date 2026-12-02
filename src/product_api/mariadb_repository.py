import asyncio
import json
from decimal import Decimal
from typing import cast

from mysql.connector.aio.connection import MySQLConnection
from mysql.connector.aio.cursor import MySQLCursor

from .contracts import Product
from .settings import DatabaseSettings


SAMPLE_SQL: str = """
SELECT id, name, price, image, description, brand, category, subcategory, attributes
FROM products
ORDER BY RAND()
LIMIT %s
"""
SEARCH_SQL: str = """
WITH terms AS (
    SELECT term
    FROM JSON_TABLE(%s, '$[*]' COLUMNS (
        term TEXT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci PATH '$'
    )) AS query_terms
)
SELECT id, name, price, image, description, brand, category, subcategory, attributes
FROM products
WHERE NOT EXISTS (
    SELECT 1 FROM terms
    WHERE LOCATE(
        term,
        CONCAT_WS(' ', name, description, brand, category, subcategory, attributes,
                  keywords, english_description)
            COLLATE utf8mb4_unicode_ci
    ) = 0
)
ORDER BY
    CASE
        WHEN name COLLATE utf8mb4_unicode_ci =
             CONVERT(%s USING utf8mb4) COLLATE utf8mb4_unicode_ci THEN 0
        WHEN NOT EXISTS (
            SELECT 1 FROM terms
            WHERE LOCATE(term, name COLLATE utf8mb4_unicode_ci) = 0
        ) THEN 1
        ELSE 2
    END,
    id
LIMIT %s
"""
HEALTH_SQL: str = "SELECT id FROM products LIMIT 1"
PLACEHOLDER_IMAGE: str = "/product-image-placeholder"

type ProductRow = tuple[int, str, int, str, str, str, str, str, str]


class MariaDbProductRepository:
    def __init__(
        self, settings: DatabaseSettings, *, repository_timeout_seconds: float = 0.5
    ) -> None:
        self._settings: DatabaseSettings = settings
        self._statement_timeout: Decimal = min(
            Decimal("0.25"), Decimal(str(repository_timeout_seconds)) / 2
        )

    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        return self._products(await self._read(SAMPLE_SQL, (limit,)))

    async def search(self, query: str, *, limit: int) -> tuple[Product, ...]:
        words: list[str] = query.split()
        if not words:
            return ()
        phrase: str = " ".join(words)
        terms: str = json.dumps(list(dict.fromkeys(words)), ensure_ascii=False)
        return self._products(await self._read(SEARCH_SQL, (terms, phrase, limit)))

    async def check_health(self) -> None:
        await self._read(HEALTH_SQL)

    async def _read(
        self, sql: str, params: tuple[str | int, ...] = ()
    ) -> list[tuple[object, ...]]:
        connection: MySQLConnection = MySQLConnection(
            host=self._settings.host,
            port=self._settings.port,
            user=self._settings.user,
            password=self._settings.password,
            database="htzshop",
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
            autocommit=True,
        )
        try:
            await connection.connect()
            cursor: MySQLCursor = await connection.cursor(prepared=True)
            await cursor.execute(
                "SET SESSION max_statement_time = %s", (self._statement_timeout,)
            )
            await cursor.execute(sql, params)
            rows: list[tuple[object, ...]] = await cursor.fetchall()
            await connection.close()
            return rows
        except (Exception, asyncio.CancelledError):
            await connection.shutdown()
            raise

    @staticmethod
    def _products(rows: list[tuple[object, ...]]) -> tuple[Product, ...]:
        products: list[Product] = []
        for row in cast(list[ProductRow], rows):
            (
                product_id,
                name,
                price,
                image,
                description,
                brand,
                category,
                subcategory,
                attributes,
            ) = row
            display_name: str = name[:200]
            products.append(
                Product(
                    id=product_id,
                    name=display_name if display_name.strip() else str(product_id),
                    price=price,
                    image_url=image if image.strip() else PLACEHOLDER_IMAGE,
                    description=description,
                    brand=brand,
                    category=category,
                    subcategory=subcategory,
                    attributes=attributes,
                )
            )
        return tuple(products)
