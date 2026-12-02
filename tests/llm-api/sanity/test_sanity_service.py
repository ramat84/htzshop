from __future__ import annotations

import signal
import socket
import unittest
from collections.abc import Callable
from typing import Any, Final

from sanity.documents import DESIGN, DocumentedService, documented_headers, run_documented_start
from support import ENDPOINT, Answer, Json, Reply, StandIn, not_found, search_then_select, tool_answer, web_api

PRODUCTS: Final[list[Json]] = [
    {"id": "p1", "name": "מברשת לשיער כלבים", "price": 49, "image_url": "/first", "attributes": "צבע כחול"},
    {"id": 2, "name": "Couch vacuum <b>&\"", "price": 1, "image_url": "/second"},
    {"id": "p3", "name": "Unrelated", "price": 4, "image_url": "/third"},
]
QUERY: Final[str] = "משהו לניקוי dog hair מהספה"


def designed_text(outcome: str) -> str:
    line: str = next(line for line in DESIGN.splitlines() if line.startswith(f"| `{outcome}` |"))
    return line.split("|")[3].strip().strip("`")


def reject(_: Json) -> tuple[int, dict[str, str], bytes]:
    return tool_answer("reject_query", {})


class ServiceCase(unittest.TestCase):
    def assert_empty_answer(self, reply: Reply, status: int, outcome: str) -> None:
        expected: Json = {"status_code": status, "status_text": designed_text(outcome), "results": []}
        self.assertEqual((reply.status, reply.json), (status, expected))
        self.assertEqual(reply.headers["content-type"], "application/json")

    def start(self, llm: StandIn, catalog: StandIn) -> DocumentedService:
        service: DocumentedService = DocumentedService(
            {"TEST_LLM_URL": llm.url, "WEB_API_BASE_URL": catalog.url}
        )
        self.addCleanup(service.stop)
        return service

    def stand_in(self, answer: Callable[[Any], Answer]) -> StandIn:
        stand_in: StandIn = StandIn(answer)
        self.addCleanup(stand_in.close)
        return stand_in


class SearchTest(ServiceCase):
    def test_full_search_with_matches_returns_selected_products_unchanged_unique_in_llm_order(self) -> None:
        llm: StandIn = self.stand_in(search_then_select(["שיער כלבים", "vacuum"], ["2", "p1", "2", "made-up"]))
        catalog: StandIn = self.stand_in(web_api(*PRODUCTS))
        service: DocumentedService = self.start(llm, catalog)

        reply: Reply = service.search(QUERY)

        self.assertEqual(reply.status, 200, reply.body)
        self.assertEqual(
            reply.json,
            {"status_code": 200, "status_text": designed_text("FOUND"), "results": [PRODUCTS[1], {key: value for key, value in PRODUCTS[0].items() if key != "attributes"}]},
        )
        self.assertIs(type(reply.json["results"][0]["price"]), int)
        self.assertEqual(catalog.requests, [{"q": [QUERY]}, {"q": ["שיער כלבים"]}, {"q": ["vacuum"]}])
        self.assertEqual([path for path, _, _ in catalog.raw_requests], ["/api/products/search"] * 3)
        self.assertEqual(len(llm.requests), 2)
        self.assertEqual(
            {name: reply.headers.get(name) for name in documented_headers()}, documented_headers()
        )

    def test_irrelevant_query_in_two_languages_and_empty_after_filter_answer_identical_advice(self) -> None:
        llm: StandIn = self.stand_in(reject)
        catalog: StandIn = self.stand_in(web_api(*PRODUCTS))
        service: DocumentedService = self.start(llm, catalog)

        replies: list[Reply] = [
            service.search(query)
            for query in ("What is the weather today in France", "מה מזג האוויר היום בצרפת", "!?", "")
        ]

        for reply in replies:
            self.assert_empty_answer(reply, 400, "IRRELEVANT")
        self.assertEqual({reply.body for reply in replies}, {replies[0].body})
        self.assertEqual(len(llm.requests), 2, "only the two irrelevant queries may reach the LLM")
        self.assertEqual(
            catalog.requests,
            [{"q": ["What is the weather today in France"]}, {"q": ["מה מזג האוויר היום בצרפת"]}],
        )

    def test_empty_after_filter_query_answers_advice_without_any_dependency_call(self) -> None:
        llm: StandIn = self.stand_in(reject)
        catalog: StandIn = self.stand_in(web_api(*PRODUCTS))
        service: DocumentedService = self.start(llm, catalog)

        reply: Reply = service.search("!‮\U0001f600\u0000١")

        self.assert_empty_answer(reply, 400, "IRRELEVANT")
        self.assertEqual((llm.requests, catalog.requests), ([], []))

    def test_web_api_without_products_answers_404_with_empty_results(self) -> None:
        llm: StandIn = self.stand_in(search_then_select(["כלום"], []))
        catalog: StandIn = self.stand_in(lambda _: not_found())
        service: DocumentedService = self.start(llm, catalog)

        self.assert_empty_answer(service.search(QUERY), 404, "NO_RESULTS")
        self.assertEqual(len(catalog.requests), 3)

    def test_products_without_selection_answer_404_with_empty_results(self) -> None:
        llm: StandIn = self.stand_in(search_then_select(["couch"], []))
        catalog: StandIn = self.stand_in(web_api(*PRODUCTS))
        service: DocumentedService = self.start(llm, catalog)

        self.assert_empty_answer(service.search(QUERY), 404, "NO_RESULTS")

    def test_unknown_paths_and_other_method_answer_three_field_refusals(self) -> None:
        llm: StandIn = self.stand_in(reject)
        catalog: StandIn = self.stand_in(web_api(*PRODUCTS))
        service: DocumentedService = self.start(llm, catalog)

        for path in ("/", "/docs", "/openapi.json", "/health", f"{ENDPOINT}/"):
            with self.subTest(path=path):
                self.assert_empty_answer(service.request("GET", path), 404, "UNKNOWN_PATH")
        refused: Reply = service.request("GET", ENDPOINT)
        self.assert_empty_answer(refused, 405, "METHOD_NOT_ALLOWED")
        self.assertEqual(refused.headers.get("allow"), "POST")
        self.assertEqual((llm.requests, catalog.requests), ([], []))


class StartAndStopTest(ServiceCase):
    def test_start_without_dependencies_answers_and_writes_nothing_to_standard_error(self) -> None:
        with DocumentedService() as service:
            reply: Reply = service.search("!")
            self.assert_empty_answer(reply, 400, "IRRELEVANT")
            self.assertEqual([line["reason"] for line in service.log_lines(1)], ["empty_query"])
            self.assertEqual(service.errors(), "")

    def test_stop_signals_after_a_search_end_the_process_without_stack_trace(self) -> None:
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=number.name):
                llm: StandIn = self.stand_in(search_then_select(["couch"], ["p1"]))
                service: DocumentedService = self.start(llm, self.stand_in(web_api(*PRODUCTS)))
                self.assertEqual(service.search(QUERY).status, 200)

                service.process.send_signal(number)
                code: int = service.process.wait(10)

                self.assertNotIn("Traceback", service.errors())
                self.assertIn(code, (0, -number), service.errors())
                with self.assertRaises(ConnectionRefusedError):
                    socket.create_connection(("127.0.0.1", service.port), 1)


class RefuseToStartTest(unittest.TestCase):
    def assert_refused(self, name: str, value: str | None, message: str) -> None:
        result = run_documented_start({name: value})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stderr.startswith(f"error: {message}"), result.stderr)
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        self.assertEqual(result.stdout, "")
        if value:
            self.assertNotIn(value, result.stderr)

    def test_missing_required_setting_ends_process_naming_it(self) -> None:
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"):
            for value in (None, ""):
                with self.subTest(name=name, value=value):
                    self.assert_refused(name, value, f"{name}\n")

    def test_invalid_required_setting_ends_process_naming_it_without_its_value(self) -> None:
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"):
            with self.subTest(name=name):
                self.assert_refused(name, "canary value", f"{name}\n")

    def test_invalid_optional_setting_ends_process_naming_it_without_its_value(self) -> None:
        self.assert_refused("WEB_API_BASE_URL", "http://user:canary@host", "invalid setting WEB_API_BASE_URL: ")
