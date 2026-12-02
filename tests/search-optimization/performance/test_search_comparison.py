import json
import math
import platform
import statistics
import time
import unittest
from dataclasses import replace

import httpx2
import mysql.connector
from llm_api.app import create_app as create_agent_app
from llm_api.limits import CircuitBreaker
from llm_api.llm import LlmAnswer, Message, ToolSpec
from llm_api.settings import load_settings
from llm_api.web_api import HttpWebApi
from product_api.app import create_app as create_product_app
from product_api.contracts import ApiLimits
from product_api.mariadb_repository import SEARCH_SQL, MariaDbProductRepository
from product_api.settings import DatabaseSettings
from starlette.types import ASGIApp

from support import DB_HOST, DB_PASSWORD, DB_PORT, DB_USER, ROOT, sql


FIXTURES = json.loads((ROOT / "tests/search-optimization/fixtures.json").read_text())
SAMPLES = 30
WARMUPS = 5
# Exact search predicate from the pre-enrichment repository.
LEGACY_SQL = """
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
        CONCAT_WS(' ', name, description, brand, category, subcategory, attributes)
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


class LegacyRepository(MariaDbProductRepository):
    async def _read(
        self, sql: str, params: tuple[str | int, ...] = ()
    ) -> list[tuple[object, ...]]:
        return await super()._read(LEGACY_SQL if sql == SEARCH_SQL else sql, params)


class CountingTransport(httpx2.ASGITransport):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app=app)
        self.calls = 0

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        return await super().handle_async_request(request)


class FixtureModel:
    def has_free_worker(self) -> bool:
        return True

    def __init__(self, fixtures: dict[str, dict[str, str | list[str] | list[int]]]) -> None:
        self.fixtures = fixtures
        self.calls = 0

    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        self.calls += 1
        shopper_query = json.loads(messages[0]["content"][0]["text"])["shopper_query"]
        fixture = self.fixtures[shopper_query]
        if len(messages) == 1:
            return self.tool("search_products", {"terms": fixture["agent_first_terms"]})
        evidence = messages[-1]["content"][0]["toolResult"]["content"][0]["json"]
        if not evidence["products"]:
            return self.tool("search_products", {"terms": fixture["fallback"]})
        ids = [str(product["id"]) for product in evidence["products"]]
        return self.tool("select_products", {"product_ids": ids})

    def tool(self, name: str, arguments: dict[str, list[str]]) -> LlmAnswer:
        return LlmAnswer("tool_use", [
            {"toolUse": {"toolUseId": f"fixture-{self.calls}", "name": name,
                         "input": arguments}}
        ])


def utf8_literal(value: str) -> str:
    return f"CONVERT(X'{value.encode('utf-8').hex()}' USING utf8mb4)"


def latency(samples: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 3),
    }


class SearchComparisonTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.products = FIXTURES["products"]
        self.distractor_id = 101000
        self.end_id = self.distractor_id + FIXTURES["distractor_count"]
        self.addCleanup(sql, f"DELETE FROM htzshop.products WHERE id BETWEEN 100001 AND {self.end_id - 1}")
        for product in self.products:
            self.seed_product(product)
        distractor = FIXTURES["distractor"]
        sql(f"""
            INSERT INTO htzshop.products (id, name, description, price, image)
            SELECT {self.distractor_id} + seq - 1, {utf8_literal(distractor['name'])},
                   {utf8_literal(distractor['description'])}, 10, ''
            FROM htzshop.seq_1_to_{FIXTURES['distractor_count']};
        """)

    def seed_product(self, product: dict[str, int | str]) -> None:
        sql(f"""
            INSERT INTO htzshop.products (id, name, description, price, image)
            VALUES ({product['id']}, {utf8_literal(product['name'])},
                    {utf8_literal(product['description'])}, 10, '');
        """)

    def enrich(self) -> None:
        ranges = [(product, product["id"], product["id"]) for product in self.products]
        ranges.append((FIXTURES["distractor"], self.distractor_id, self.end_id - 1))
        for product, first_id, last_id in ranges:
            sql(f"""
                UPDATE htzshop.products
                SET keywords = {utf8_literal(product['keywords'])},
                    english_description = {utf8_literal(product['english_description'])}
                WHERE id BETWEEN {first_id} AND {last_id}
            """)

    async def measure(
        self, phase: str, connection: mysql.connector.MySQLConnection
    ) -> dict[str, dict[str, object]]:
        repository_type = LegacyRepository if phase == "legacy" else MariaDbProductRepository
        repository = repository_type(DatabaseSettings(DB_HOST, DB_PORT, DB_USER, DB_PASSWORD))
        product_app = create_product_app(repository, ApiLimits(search_limit=2, rate_capacity=500))
        fixtures = {fixture["shopper_query"]: fixture for fixture in FIXTURES["queries"]}
        model = FixtureModel(fixtures)
        transport = CountingTransport(product_app)
        settings = replace(load_settings({}), client_rate_burst=1000, global_rate_burst=1000)
        api = HttpWebApi(settings.web_api_base_url, settings.web_api_timeout_seconds,
                         settings.web_api_connections, CircuitBreaker(5, 10, time.monotonic),
                         retrieval=True, transport=transport)
        agent_app = create_agent_app(settings, llm=model, web_api=api)
        records = {}
        with connection.cursor(prepared=True) as cursor:
            async with (
                httpx2.AsyncClient(transport=httpx2.ASGITransport(app=product_app),
                                   base_url="http://localhost") as product_client,
                httpx2.AsyncClient(transport=httpx2.ASGITransport(app=agent_app),
                                   base_url="http://localhost") as agent_client,
            ):
                for shopper_query, fixture in fixtures.items():
                    query = " ".join(fixture["terms"])
                    expected = fixture["enriched_ids"] if phase == "enriched" else fixture["baseline_ids"]
                    product_times, sql_times, agent_times = [], [], []
                    call_counts = set()
                    for index in range(WARMUPS + SAMPLES):
                        start = time.perf_counter_ns()
                        product = await product_client.post("/api/products/search", json={"q": fixture["terms"]})
                        product_ms = (time.perf_counter_ns() - start) / 1_000_000
                        self.assertEqual(product.status_code, 200 if expected else 404, product.text)
                        ids = [item["id"] for item in product.json()["results"]]
                        self.assertEqual(ids, expected, (phase, query))

                        params = (json.dumps(fixture["terms"], ensure_ascii=False), query, 2)
                        statement = LEGACY_SQL if phase == "legacy" else SEARCH_SQL
                        start = time.perf_counter_ns()
                        cursor.execute(statement, params)
                        rows = cursor.fetchall()
                        sql_ms = (time.perf_counter_ns() - start) / 1_000_000
                        self.assertEqual([row[0] for row in rows], expected, (phase, query))

                        prior_web, prior_model = transport.calls, model.calls
                        start = time.perf_counter_ns()
                        agent = await agent_client.post("/api/products/agent-search", json={"q": shopper_query})
                        agent_ms = (time.perf_counter_ns() - start) / 1_000_000
                        self.assertEqual(agent.status_code, 200, (phase, query, agent.text))
                        agent_ids = [str(item["id"]) for item in agent.json()["results"]]
                        self.assertIn(str(fixture["expected_relevant_ids"][0]), agent_ids, (phase, query))
                        if index >= WARMUPS:
                            call_counts.add((transport.calls - prior_web, model.calls - prior_model))
                            product_times.append(product_ms)
                            sql_times.append(sql_ms)
                            agent_times.append(agent_ms)

                    self.assertEqual(len(call_counts), 1, (phase, query, call_counts))
                    web_calls, model_calls = call_counts.pop()
                    records[query] = {
                        "expected_relevant_ids": fixture["expected_relevant_ids"],
                        "ids": ids,
                        "relevant_hits": len(set(ids).intersection(fixture["expected_relevant_ids"])),
                        "relevant_ranks": {i: ids.index(i) + 1 for i in ids if i in fixture["expected_relevant_ids"]},
                        "product_api": latency(product_times),
                        "sql_roundtrip": latency(sql_times),
                        "agent_endpoint": latency(agent_times),
                        "shopper_query": shopper_query,
                        "web_calls": web_calls,
                        "model_calls": model_calls,
                    }
        await api.close()
        return records

    async def test_paired_search_preserves_legacy_ranks_and_improves_bilingual_retrieval(self) -> None:
        connection = mysql.connector.connect(
            host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
            database="htzshop", charset="utf8mb4", autocommit=True,
        )
        self.addCleanup(connection.close)
        evidence = {
            "mariadb": sql("SELECT VERSION()"),
            "python": platform.python_version(),
            "system": platform.platform(),
            "catalog_rows": len(self.products) + FIXTURES["distractor_count"],
            "samples_per_query": SAMPLES,
            "warmups": WARMUPS,
        }
        evidence["legacy"] = await self.measure("legacy", connection)
        evidence["null"] = await self.measure("null", connection)
        self.enrich()
        evidence["enriched"] = await self.measure("enriched", connection)
        print("SEARCH_COMPARISON " + json.dumps(evidence, ensure_ascii=False), flush=True)
        for baseline, enriched in zip(evidence["null"].values(), evidence["enriched"].values()):
            if not baseline["ids"]:
                self.assertLess(baseline["relevant_ranks"].keys(), enriched["relevant_ranks"].keys())
                self.assertLess(enriched["web_calls"], baseline["web_calls"])
                self.assertLess(enriched["model_calls"], baseline["model_calls"])
