import json
import time
import unittest

import httpx2
from starlette.types import ASGIApp

from llm_api.app import create_app
from llm_api.limits import CircuitBreaker
from llm_api.llm import ClaudeLlm, OpenAiCompatibleLlm
from llm_api.settings import Provider, Settings, SettingsError, load_settings
from llm_api.web_api import HttpWebApi

PATH: str = "/api/products/agent-search"
CLAUDE: dict[str, str] = {"ANTHROPIC_MODEL": "test-model", "ANTHROPIC_API_KEY": "test-key"}
COMPATIBLE: dict[str, str] = {
    "LLM_PROVIDER": "openai-compatible",
    "OPENAI_COMPATIBLE_BASE_URL": "https://compatible.example.test/base/v1/",
    "OPENAI_COMPATIBLE_MODEL": "test/model",
    "OPENAI_COMPATIBLE_API_KEY": "test-key",
}


def breaker() -> CircuitBreaker:
    return CircuitBreaker(5, 10, time.monotonic)


def product(identifier: int, name: str) -> dict[str, str | int]:
    return {
        "id": identifier,
        "name": name,
        "price": 12,
        "image_url": "/product-image-placeholder",
        "description": "קטלוג" * 100,
    }


class ProviderTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_claude_refines_and_returns_only_ranked_catalog_fields(self) -> None:
        await self._round_trip(claude=True)

    async def test_compatible_refines_and_returns_only_ranked_catalog_fields(self) -> None:
        await self._round_trip(claude=False)

    async def _round_trip(self, *, claude: bool) -> None:
        settings: Settings = load_settings(
            {**(CLAUDE if claude else COMPATIBLE), "LLM_API_MAX_SEARCHES": "3"}
        )
        original_query = " !Quiet   Kettle! "
        q1, q2, q3 = ("unmatched",), ("Quiet",), ("קומקום",)
        catalog_cases: dict[tuple[str, ...], list[dict[str, str | int]]] = {
            (original_query,): [],
            q1: [],
            q2: [product(1, "Travel kettle")],
            q3: [product(2, "Quiet Kettle"), product(3, "קומקום")],
        }
        catalog_calls: list[tuple[str, ...]] = []
        provider_calls: list[httpx2.Request] = []
        actions: list[tuple[str, dict[str, list[str]]]] = [
            ("search_products", {"terms": [*q1, *q2]}),
            ("search_products", {"terms": list(q3)}),
            ("select_products", {"product_ids": ["unknown", "3", "1", "3"]}),
        ]

        def catalog(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(request.url.path, "/api/products/search")
            self.assertEqual(request.headers.get("X-HTZShop-Retrieval"), "1")
            terms: tuple[str, ...] = tuple(json.loads(request.content)["q"])
            catalog_calls.append(terms)
            items: list[dict[str, str | int]] = catalog_cases[terms]
            status: int = 200 if items else 404
            return httpx2.Response(status, json={
                "status_code": status, "status_text": "catalog", "results": items,
            })

        def provider(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(catalog_calls[0], (original_query,))
            step: int = len(provider_calls)
            provider_calls.append(request)
            name, arguments = actions[step]
            payload = json.loads(request.content)
            messages = payload["messages"]
            if claude:
                self.assertEqual(str(request.url), "https://api.anthropic.com/v1/messages")
                self.assertEqual(request.headers["anthropic-version"], "2023-06-01")
                self.assertEqual(request.headers["x-api-key"], "test-key")
                self.assertEqual(payload["max_tokens"], 1024)
                self.assertTrue(payload["system"])
                self.assertEqual(json.loads(messages[0]["content"][0]["text"]),
                                 {"shopper_query": "Quiet Kettle"})
                offered: set[str] = {tool["name"] for tool in payload["tools"]}
                if step:
                    call = messages[-2]["content"][-1]
                    reply = messages[-1]["content"][0]
                    self.assertEqual((messages[-2]["role"], messages[-1]["role"]),
                                     ("assistant", "user"))
                    self.assertEqual(call["id"], reply["tool_use_id"])
                    self.assertEqual((call["type"], reply["type"]), ("tool_use", "tool_result"))
                    evidence = json.loads(reply["content"])
                body = {"role": "assistant", "stop_reason": "tool_use", "content": [
                    {"type": "text", "text": "private provider text"},
                    {"type": "tool_use", "id": f"call_{step}", "name": name, "input": arguments},
                ]}
            else:
                self.assertEqual(str(request.url), "https://compatible.example.test/base/v1/chat/completions")
                self.assertEqual(request.headers["authorization"], "Bearer test-key")
                self.assertEqual(payload["max_completion_tokens"], 1024)
                self.assertEqual(messages[0]["role"], "system")
                self.assertEqual(json.loads(messages[1]["content"]), {"shopper_query": "Quiet Kettle"})
                offered = {tool["function"]["name"] for tool in payload["tools"]}
                if step:
                    call = messages[-2]["tool_calls"][0]
                    reply = messages[-1]
                    self.assertEqual((messages[-2]["role"], reply["role"]), ("assistant", "tool"))
                    self.assertEqual(call["id"], reply["tool_call_id"])
                    evidence = json.loads(reply["content"])
                body = {"choices": [{"finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": "private provider text",
                    "tool_calls": [{"id": f"call_{step}", "type": "function", "function": {
                        "name": name, "arguments": json.dumps(arguments),
                    }}],
                }}]}
            self.assertEqual(offered, (
                {"search_products", "reject_query"},
                {"search_products", "select_products"},
                {"select_products"},
            )[step])
            if step:
                self.assertEqual(call["id"], f"call_{step - 1}")
                self.assertEqual([item["id"] for item in evidence["products"]],
                                 ["1"] if step == 1 else ["2", "3"])
                self.assertEqual(evidence["searches_left"], 2 - step)
                self.assertTrue(all(len(item["description"]) == 200 for item in evidence["products"]))
            return httpx2.Response(200, json=body)

        adapter: ClaudeLlm | OpenAiCompatibleLlm = (ClaudeLlm if claude else OpenAiCompatibleLlm)(
            settings, breaker(), httpx2.MockTransport(provider),
        )
        catalog_api: HttpWebApi = HttpWebApi("http://website-api", 2, 2, breaker(),
                                            httpx2.MockTransport(catalog))
        self.addAsyncCleanup(adapter.close)
        self.addAsyncCleanup(catalog_api.close)
        app: ASGIApp = create_app(settings, llm=adapter, web_api=catalog_api)
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                    base_url="http://llm-api") as client:
            response: httpx2.Response = await client.post(PATH, json={"q": original_query})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(catalog_calls, [(original_query,), q1, q2, q3])
        self.assertEqual([p["id"] for p in response.json()["results"]], [2, 3, 1])
        self.assertTrue(all(p.keys() == {"id", "name", "price", "image_url"}
                            for p in response.json()["results"]))
        self.assertNotIn("private provider text", response.text)

    async def test_keyword_passes_raw_query_once_and_readiness_uses_no_dependencies(self) -> None:
        calls: list[dict[str, list[str]]] = []

        def catalog(request: httpx2.Request) -> httpx2.Response:
            calls.append(json.loads(request.content))
            self.assertNotIn("X-HTZShop-Retrieval", request.headers)
            return httpx2.Response(200, json={
                "status_code": 200, "status_text": "catalog", "results": [product(-2, "Kettle")],
            })

        web: HttpWebApi = HttpWebApi("http://website-api", 2, 2, breaker(),
                                    httpx2.MockTransport(catalog), retrieval=False)
        self.addAsyncCleanup(web.close)
        app: ASGIApp = create_app(load_settings({}), web_api=web)
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                    base_url="http://llm-api") as client:
            health: httpx2.Response = await client.get("/healthz")
            self.assertEqual((health.status_code, health.json()), (200, {"status": "ok"}))
            self.assertEqual(calls, [])
            response: httpx2.Response = await client.post(PATH, json={"q": "  word? "})
        self.assertEqual(calls, [{"q": ["  word? "]}])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["results"], [
            {"id": -2, "name": "Kettle", "price": 12, "image_url": "/product-image-placeholder"}
        ])


class ProviderSettingsTests(unittest.TestCase):
    def test_default_selects_keyword_and_explicit_keyword_ignores_provider_values(self) -> None:
        self.assertIs(load_settings({}).provider, Provider.KEYWORD)
        self.assertIs(load_settings(CLAUDE).provider, Provider.ANTHROPIC)
        settings: Settings = load_settings({"LLM_PROVIDER": "keyword", "ANTHROPIC_API_KEY": "unused"})
        self.assertIs(settings.provider, Provider.KEYWORD)
        self.assertEqual(settings.provider_api_key, "")

    def test_compatible_requires_an_https_origin_without_credentials_query_or_fragment(self) -> None:
        setting: str = "OPENAI_COMPATIBLE_BASE_URL"
        for url in ("", "http://example.test", "https://user:secret@example.test",
                    "https://example.test?secret=true", "https://example.test/#secret"):
            with self.subTest(url=url), self.assertRaises(SettingsError) as caught:
                load_settings(COMPATIBLE | {setting: url})
            self.assertEqual(str(caught.exception), setting)

    def test_force_http_true_allows_an_http_compatible_url(self) -> None:
        values: dict[str, str] = COMPATIBLE | {"OPENAI_COMPATIBLE_BASE_URL": "http://10.0.0.1:1234/v1/"}
        for flag in ("", "false"):
            with self.subTest(flag=flag), self.assertRaises(SettingsError):
                load_settings(values | {"LLM_FORCE_HTTP": flag})
        settings: Settings = load_settings(values | {"LLM_FORCE_HTTP": "true"})
        self.assertEqual(settings.compatible_base_url, "http://10.0.0.1:1234/v1")

    def test_force_http_keeps_the_other_url_rules_and_accepts_https(self) -> None:
        forced: dict[str, str] = COMPATIBLE | {"LLM_FORCE_HTTP": "true"}
        self.assertEqual(
            load_settings(forced).compatible_base_url, "https://compatible.example.test/base/v1"
        )
        for url in ("", "ftp://example.test", "http://user:secret@example.test",
                    "http://example.test?secret=true", "http://example.test/#secret",
                    "http://example.test/../v1"):
            with self.subTest(url=url), self.assertRaisesRegex(
                SettingsError, "^OPENAI_COMPATIBLE_BASE_URL$"
            ):
                load_settings(forced | {"OPENAI_COMPATIBLE_BASE_URL": url})

    def test_force_http_rejects_values_other_than_true_and_false(self) -> None:
        for flag in ("1", "yes", "TRUE", " true"):
            with self.subTest(flag=flag), self.assertRaisesRegex(SettingsError, "^LLM_FORCE_HTTP$"):
                load_settings(COMPATIBLE | {"LLM_FORCE_HTTP": flag})

    def test_compatible_key_is_optional_and_settings_do_not_display_it(self) -> None:
        self.assertEqual(load_settings(COMPATIBLE | {"OPENAI_COMPATIBLE_API_KEY": ""}).provider_api_key, "")
        self.assertNotIn("test-key", repr(load_settings(COMPATIBLE)))
        with self.assertRaisesRegex(SettingsError, "^OPENAI_COMPATIBLE_MODEL$"):
            load_settings(COMPATIBLE | {"OPENAI_COMPATIBLE_MODEL": ""})
