import json
import unittest
from dataclasses import replace
from typing import Any

from tests.shop.support import (
    AgentReply,
    AgentServer,
    PhpServer,
    agent_reply,
    extract_initial_data,
    http_get,
)

PRODUCT = {"id": 17, "name": "מטגן Air Fryer XL", "price": 0, "image_url": "https://fixture.invalid/item.png"}


class AgentCatalogTests(unittest.TestCase):
    def test_preserves_order_and_projects_card_fields(self) -> None:
        products = [
            {**PRODUCT, "id": 19, "description": "internal metadata"},
            {**PRODUCT, "id": -9, "price": -1},
            {**PRODUCT, "id": "P1", "price": 123},
        ]
        self.assertEqual(self.search(agent_reply(products))[1]["products"], [
            {**PRODUCT, "id": "19"},
            {**PRODUCT, "id": "-9", "price": -1},
            {**PRODUCT, "id": "P1", "price": 123},
        ])

    def test_uses_placeholder_for_missing_or_unsafe_images(self) -> None:
        values = ["https://fixture.invalid/1", "http://fixture.invalid/2", "data:image/png", "javascript:x", "/missing"]
        products = [{**PRODUCT, "id": index, "image_url": url} for index, url in enumerate(values)]
        products.append({"id": 200, "name": "No image", "price": 7})
        _, page = self.search(agent_reply(products))
        self.assertEqual([p["image_url"] for p in page["products"]], values[:2] + [""] * 4)

    def test_no_results_and_irrelevant_render_empty_search(self) -> None:
        for code in (404, 400):
            with self.subTest(code=code):
                status, page = self.search(agent_reply([], code))
                self.assertEqual((status, page["page"], page["products"], page["error"]), (200, "search", [], None))

    def test_passes_agent_message_to_found_and_empty_pages(self) -> None:
        found = "לא מצאתי את הדגם המבוקש, אבל הנה מוצרים דומים."
        status, page = self.search(agent_reply([PRODUCT], message=found))
        self.assertEqual((status, page["message"], len(page["products"])), (200, found, 1))
        suggestion = "לא נמצאו תוצאות. אולי כדאי לחפש: מטגן, סיר."
        status, page = self.search(agent_reply([], 404, message=suggestion))
        self.assertEqual((status, page["message"], page["products"]), (200, suggestion, []))
        status, page = self.search(agent_reply([PRODUCT]))
        self.assertEqual((status, page["message"]), (200, None))

    def test_invalid_agent_message_returns_generic_503(self) -> None:
        for reply in (
            agent_reply([PRODUCT], message=""),
            agent_reply([PRODUCT], message="  "),
            agent_reply([PRODUCT], message=7),
            agent_reply([PRODUCT], message="א" * 301),
            agent_reply([], 400, message="שלום"),
        ):
            with self.subTest(body=reply.body):
                self.assert_error(reply)

    def test_invalid_status_or_upstream_error_returns_generic_503(self) -> None:
        for reply in (
            agent_reply([], 404, text="לא נמצא: הכתובת המבוקשת אינה קיימת."),
            agent_reply([], 400, text="unrelated bad request"),
            agent_reply([], 429), agent_reply([], 500), agent_reply([], 503),
            replace(agent_reply([PRODUCT]), status=307, headers=(("Location", "/api/products/agent-search"),)),
        ):
            with self.subTest(status=reply.status, body=reply.body):
                self.assert_error(reply)

    def test_malformed_media_or_envelope_returns_generic_503(self) -> None:
        valid = agent_reply([PRODUCT])
        for reply in (
            replace(valid, media_type="text/html"),
            replace(valid, media_type="application/json; charset=latin1"),
            replace(valid, headers=(("Content-Encoding", "gzip"),)),
            replace(valid, headers=(("Content-Type", "application/json"),)),
            replace(valid, body=b'{"unexpected":"body"}'),
            replace(valid, body=b'{"status_code":200,"status_text":"ok","results":{}}'),
            replace(valid, body=b'{"status_code":404,"status_text":"ok","results":[]}'),
            agent_reply([]),
            agent_reply([PRODUCT], 404),
        ):
            with self.subTest(reply=reply):
                self.assert_error(reply)

    def test_invalid_required_product_fields_reject_entire_response(self) -> None:
        for invalid in (
            {"id": True}, {"id": None}, {"name": ""}, {"name": "א" * 201},
            {"price": None}, {"price": 4.5}, {"price": True},
        ):
            with self.subTest(invalid=invalid):
                self.assert_error(agent_reply([PRODUCT, {**PRODUCT, **invalid}]))

    def test_accepts_exact_body_limit_and_rejects_one_extra_byte(self) -> None:
        envelope = {"status_code": 200, "status_text": "ok", "results": [PRODUCT]}
        base = json.dumps(envelope, ensure_ascii=False).encode()
        body = base + b" " * (262144 - len(base))
        status, page = self.search(AgentReply(200, body))
        self.assertEqual((status, page["products"]), (200, [{**PRODUCT, "id": "17"}]))
        self.assert_error(AgentReply(200, body + b" "))

    def test_accepts_agent_limit_and_rejects_one_extra_result(self) -> None:
        products = [
            {**PRODUCT, "id": index, "name": "א" * 200} for index in range(50)
        ]
        status, page = self.search(agent_reply(products))
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in page["products"]], list(map(str, range(50))))
        self.assert_error(agent_reply([*products, PRODUCT]))

    def assert_error(self, reply: AgentReply) -> None:
        status, page = self.search(reply)
        self.assertEqual((status, page["page"], page["products"]), (503, "error", []))
        self.assertIn("לא ניתן לטעון את קטלוג המוצרים", page["error"])

    def search(self, response: AgentReply) -> tuple[int, dict[str, Any]]:
        with AgentServer(response) as agent, PhpServer({"LLM_API_BASE_URL": agent.url}) as shop:
            status, _, html = http_get(shop.base_url + "/search/Fryer")
            self.assertEqual(agent.requests, [
                ("POST", "/api/products/agent-search", "application/json", {"q": "Fryer"}),
            ])
        return status, extract_initial_data(html)
