import json
import time
import unittest
from typing import Final

import httpx2
from starlette.types import ASGIApp

from llm_api.app import create_app as create_agent_app
from llm_api.limits import CircuitBreaker
from llm_api.llm import LlmAnswer, Message, ToolSpec
from llm_api.settings import load_settings
from llm_api.web_api import HttpWebApi
from product_api.app import create_app as create_product_app
from support import sql

SEARCH: Final[str] = "/api/products/search"
AGENT_SEARCH: Final[str] = "/api/products/agent-search"
RETRIEVAL: Final[dict[str, str]] = {"X-HTZShop-Retrieval": "1"}
PUBLIC_FIELDS: Final[frozenset[str]] = frozenset({"id", "price", "name", "image_url"})
RETRIEVAL_FIELDS: Final[frozenset[str]] = PUBLIC_FIELDS | {
    "description", "brand", "category", "subcategory", "attributes",
}
KEYWORDS: Final[str] = "מטחנה handmill keywordcanary"
ENGLISH_DESCRIPTION: Final[str] = "Adjustable burrs descriptioncanary"
PRODUCT_ID: Final[int] = 410001
FIRST_ID: Final[int] = PRODUCT_ID - 10
LAST_ID: Final[int] = PRODUCT_ID + 20
type Row = tuple[int, str, str, str | None, str | None]


class CapturingProvider:
    def __init__(self) -> None:
        self.payloads: list[str] = []

    def has_free_worker(self) -> bool:
        return True

    def close(self) -> None:
        pass

    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        self.payloads.append(
            json.dumps(
                {"system": system, "messages": messages, "tools": tools}, ensure_ascii=False
            )
        )
        if len(self.payloads) == 1:
            name = "search_products"
            arguments = {"terms": ["Cedar Mill"]}
        else:
            name = "select_products"
            arguments = {"product_ids": [str(PRODUCT_ID)], "message": "הנה המטחנה שביקשת."}
        return LlmAnswer("tool_use", [
            {"toolUse": {"toolUseId": name, "name": name, "input": arguments}},
        ])


class SearchApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.addCleanup(self.delete_fixtures)
        self.app = create_product_app()
        self.product_client = self.client(self.app)

    def client(self, app: ASGIApp) -> httpx2.AsyncClient:
        client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://localhost"
        )
        self.addAsyncCleanup(client.aclose)
        return client

    @staticmethod
    def delete_fixtures() -> None:
        sql(f"DELETE FROM htzshop.products WHERE id BETWEEN {FIRST_ID} AND {LAST_ID}")

    def insert(self, *rows: Row) -> None:
        values: list[str] = []
        for product_id, name, description, keywords, english_description in rows:
            fields = ", ".join(
                "NULL" if value is None else "X'" + value.encode("utf-8").hex() + "'"
                for value in (name, description, keywords, english_description)
            )
            values.append(f"({product_id}, {fields}, 25, '')")
        sql(
            "INSERT INTO htzshop.products"
            " (id, name, description, keywords, english_description, price, image)"
            " VALUES " + ", ".join(values)
        )

    def insert_mill(self, *, enriched: bool = True) -> None:
        self.insert((
            PRODUCT_ID, "Cedar Mill", "Manual mill with two adjustable burrs",
            KEYWORDS if enriched else None, ENGLISH_DESCRIPTION if enriched else None,
        ))

    def assert_results(self, response: httpx2.Response, status: int) -> list[dict]:
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        payload = response.json()
        self.assertEqual(set(payload), {"status_code", "status_text", "results"})
        self.assertEqual(payload["status_code"], status)
        self.assertTrue(payload["status_text"])
        return payload["results"]

    def assert_enrichment_absent(self, payload: str) -> None:
        for canary in ("keywords", "english_description", "keywordcanary", "descriptioncanary"):
            self.assertNotIn(canary, payload)

    async def search_ids(self, query: str | list[str], status: int = 200) -> list[int]:
        response = await self.product_client.post(SEARCH, json={"q": query})
        return [product["id"] for product in self.assert_results(response, status)]

    async def test_enrichment_matches_new_terms_after_write(self) -> None:
        self.insert_mill(enriched=False)
        self.assertEqual(await self.search_ids("Cedar Mill"), [PRODUCT_ID])
        self.assertEqual(await self.search_ids("handmill", 404), [])

        sql(
            "UPDATE htzshop.products "
            f"SET keywords = X'{KEYWORDS.encode().hex()}', "
            f"english_description = X'{ENGLISH_DESCRIPTION.encode().hex()}' "
            f"WHERE id = {PRODUCT_ID}"
        )
        cases = (
            ("מטחנה", [PRODUCT_ID]),
            ("HANDMILL", [PRODUCT_ID]),
            ("descriptioncanary", [PRODUCT_ID]),
            (["Cedar", "מטחנה", "descriptioncanary"], [PRODUCT_ID]),
            (["Cedar", "handmill", "unmatched"], []),
            ("MillManual", []),
        )
        for query, expected in cases:
            with self.subTest(query=query):
                self.assertEqual(await self.search_ids(query, 200 if expected else 404), expected)

    async def test_exact_name_and_all_name_terms_precede_other_matches_by_id(self) -> None:
        self.insert(
            (PRODUCT_ID - 3, "Quartz", "café press", None, None),
            (PRODUCT_ID - 2, "Café Press Kit", "", None, None),
            (PRODUCT_ID - 1, "Quartz Kit", "café press", None, None),
            (PRODUCT_ID, "Café Press", "", None, None),
        )
        self.assertEqual(
            await self.search_ids("CAFÉ! \u202ePRESS"),
            [PRODUCT_ID, PRODUCT_ID - 2, PRODUCT_ID - 3, PRODUCT_ID - 1],
        )

    async def test_search_caps_ranked_results_at_ten(self) -> None:
        self.insert(*(
            (PRODUCT_ID + offset, f"Ranklimit {offset}", "", None, None)
            for offset in reversed(range(12))
        ))
        self.assertEqual(await self.search_ids("Ranklimit"), list(range(PRODUCT_ID, PRODUCT_ID + 10)))

    async def test_random_returns_four_distinct_public_products(self) -> None:
        self.insert_mill()
        remaining = set(range(PRODUCT_ID + 1, PRODUCT_ID + 6))
        self.insert(*((product_id, "Random sample", "", None, None) for product_id in remaining))

        response = await self.product_client.get("/api/products/random", headers=RETRIEVAL)
        results = self.assert_results(response, 200)
        ids = {item["id"] for item in results}
        self.assertEqual((len(results), len(ids)), (4, 4))
        self.assertLessEqual(ids, remaining | {PRODUCT_ID})
        for product in results:
            self.assertEqual(set(product), PUBLIC_FIELDS)

    async def test_random_returns_each_row_once_when_fewer_than_four_exist(self) -> None:
        self.insert_mill()
        response = await self.product_client.get("/api/products/random")
        self.assertEqual(
            [item["id"] for item in self.assert_results(response, 200)], [PRODUCT_ID]
        )

    async def test_random_on_empty_catalog_returns_404(self) -> None:
        response = await self.product_client.get("/api/products/random")
        self.assertEqual(self.assert_results(response, 404), [])

    async def test_validation_and_empty_results_use_existing_contract(self) -> None:
        cases = (
            ({"q": 42}, 400),
            ({}, 400),
            ({"q": "Cedar Mill", "keywords": "handmill"}, 400),
            ({"q": "a" * 256}, 404),
            ({"q": "a" * 257}, 422),
            ({"q": ["a"] * 20}, 404),
            ({"q": ["a"] * 21}, 422),
            ({"q": []}, 404),
            ({"q": "!_%\u202e"}, 404),
        )
        for body, status in cases:
            with self.subTest(body=body):
                response = await self.product_client.post(SEARCH, json=body)
                self.assertEqual(self.assert_results(response, status), [])

    async def test_canary_in_each_enrichment_field_can_retrieve_the_row(self) -> None:
        self.insert_mill()
        for term in ("keywordcanary", "descriptioncanary"):
            with self.subTest(term=term):
                self.assertEqual(await self.search_ids(term), [PRODUCT_ID])

    async def test_legacy_query_omits_enrichment_from_both_product_response_forms(self) -> None:
        self.insert_mill()
        for headers, fields in (({}, PUBLIC_FIELDS), (RETRIEVAL, RETRIEVAL_FIELDS)):
            with self.subTest(headers=headers):
                response = await self.product_client.post(
                    SEARCH, json={"q": "Cedar Mill"}, headers=headers
                )
                products = self.assert_results(response, 200)
                self.assertEqual([product["id"] for product in products], [PRODUCT_ID])
                self.assertEqual(set(products[0]), fields)
                self.assert_enrichment_absent(response.text)

    async def test_legacy_query_omits_enrichment_from_agent_model_inputs(self) -> None:
        self.insert_mill()
        base_url = "http://localhost"
        settings = load_settings({
            "ANTHROPIC_API_KEY": "fixture-key",
            "ANTHROPIC_MODEL": "fixture-model",
            "WEB_API_BASE_URL": base_url,
        })
        provider = CapturingProvider()
        web_api = HttpWebApi(
            base_url, settings.web_api_timeout_seconds, settings.web_api_connections,
            CircuitBreaker(settings.breaker_failures, settings.breaker_seconds, time.monotonic),
            transport=httpx2.ASGITransport(app=self.app),
        )
        self.addAsyncCleanup(web_api.close)
        agent = self.client(create_agent_app(settings, llm=provider, web_api=web_api))

        response = await agent.post(AGENT_SEARCH, json={"q": "A grinder for coffee beans"})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["id"] for item in response.json()["results"]], [PRODUCT_ID])
        self.assertEqual(len(provider.payloads), 2)
        for payload in provider.payloads:
            self.assert_enrichment_absent(payload)
        self.assertIn("Manual mill with two adjustable burrs", provider.payloads[1])
        self.assertIn('"toolResult"', provider.payloads[1])
