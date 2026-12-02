from __future__ import annotations

import socket
import subprocess
import sys
import time
import unittest
from typing import Any

from support import (
    ENDPOINT, SERVICE_DIR, Service, StandIn, clean_env, json_answer, search_then_select, web_api,
)

OK_BODY: bytes = b'{"q":"a"}'
BAD_BODY: bytes = b'{"q":"!"}'


def head(*extra: str, method: str = "POST", path: str = ENDPOINT, host: str = "localhost", content: str = "application/json") -> bytes:
    lines: list[str] = [f"{method} {path} HTTP/1.1", f"Host: {host}", f"Content-Type: {content}", *extra]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def closed_by_server(client: socket.socket, drip: bytes = b"x", seconds: float = 8.0) -> bool:
    client.settimeout(0.1)
    end: float = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            client.sendall(drip)
            if client.recv(65536) == b"":
                return True
        except TimeoutError:
            continue
        except OSError:
            return True
    return False


class ConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.llm: StandIn = StandIn(search_then_select(["a"], ["P1"]))
        self.addCleanup(self.llm.close)
        self.web: StandIn = StandIn(web_api({"id": "P1", "name": "x", "price": 1, "image_url": "/placeholder"}))
        self.addCleanup(self.web.close)

    def start(self, limit_concurrency: int = 128, **settings: str) -> Service:
        service: Service = Service(self.llm.url, self.web.url, settings, limit_concurrency)
        self.addCleanup(service.stop)
        return service

    def test_dripping_client_is_disconnected_after_every_refusal(self) -> None:
        service: Service = self.start(LLM_API_BODY_TIMEOUT_SECONDS="1")
        for framing, unread in (("Content-Length: 4000", b"{"), ("Transfer-Encoding: chunked", b"1\r\n{\r\n")):
            cases: dict[str, bytes] = {
                "404 path": head(framing, path="/x"),
                "404 host": head(framing, host="evil"),
                "405": head(framing, method="PUT"),
                "408": head(framing),
                "415": head(framing, content="text/plain"),
            }
            for name, request in cases.items():
                with self.subTest(name=name, framing=framing), service.open_socket() as client:
                    client.sendall(request + unread)
                    client.settimeout(5)
                    self.assertIn(b"HTTP/1.1 4", client.recv(65536))
                    self.assertTrue(closed_by_server(client))

    def test_partial_second_request_does_not_hold_the_connection(self) -> None:
        service: Service = self.start()
        for body in (OK_BODY, BAD_BODY):
            with self.subTest(body=body), service.open_socket() as client:
                client.sendall(head(f"Content-Length: {len(body)}") + body)
                client.settimeout(5)
                self.assertIn(b"HTTP/1.1", client.recv(65536))
                self.assertTrue(closed_by_server(client, b"P"))

    def test_pipelined_second_request_is_not_run(self) -> None:
        service: Service = self.start()
        request: bytes = head(f"Content-Length: {len(OK_BODY)}") + OK_BODY
        with service.open_socket() as client:
            client.sendall(request * 3)
            self.assertTrue(closed_by_server(client, b""))
        self.assertEqual(len(self.web.requests), 2)

    def test_refused_dripping_clients_do_not_lock_out_a_normal_request(self) -> None:
        service: Service = self.start(limit_concurrency=10, LLM_API_MAX_OPEN_REQUESTS="8")
        held: list[socket.socket] = []
        try:
            for _ in range(14):
                client: socket.socket = service.open_socket()
                held.append(client)
                client.sendall(head("Content-Length: 4000", path="/x"))
                client.settimeout(5)
                client.recv(65536)
                try:
                    client.sendall(b"x")
                except OSError:
                    continue
            self.assertEqual(service.search("a").status, 200)
        finally:
            for client in held:
                client.close()


class DisclosureTests(unittest.TestCase):
    def test_errors_print_no_trace_and_telemetry_sends_nothing(self) -> None:
        collector: StandIn = StandIn(lambda _: json_answer(200, {}))
        self.addCleanup(collector.close)
        with StandIn(lambda _: (200, {}, b"{")) as llm, StandIn(web_api()) as web:
            otel: dict[str, str] = {
                "OTEL_EXPORTER_OTLP_ENDPOINT": collector.url, "OTEL_TRACES_EXPORTER": "otlp",
                "OTEL_LOGS_EXPORTER": "otlp", "OTEL_METRICS_EXPORTER": "otlp",
            }
            with Service(llm.url, web.url, otel) as service:
                self.assertEqual(service.search("sensitivequery").status, 500)
                service.log_lines(1)
                self.assertEqual(service.errors(), "")
                self.assertNotIn("sensitivequery", service.output())
        self.assertEqual(collector.raw_requests, [])

    def test_import_opens_no_connection_and_reads_no_setting(self) -> None:
        code: str = (
            "import sys\n"
            "def hook(name, args):\n"
            "    if name in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'): raise SystemExit(name)\n"
            "sys.addaudithook(hook)\n"
            "import llm_api.main\n"
        )
        env: dict[str, str] = clean_env()
        del env["ANTHROPIC_API_KEY"], env["ANTHROPIC_MODEL"]
        result: Any = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


class RetryTests(unittest.TestCase):
    def test_throttled_llm_is_retried_once_then_answers(self) -> None:
        calls: list[int] = []
        answer = search_then_select(["a"], ["P1"])

        def llm(request: Any) -> Any:
            calls.append(1)
            if len(calls) == 1:
                return json_answer(429, {"message": "x"})
            return answer(request)

        with StandIn(llm) as provider, StandIn(web_api({"id": "P1", "name": "x", "price": 1, "image_url": "/placeholder"})) as web, Service(provider.url, web.url) as service:
            self.assertEqual(service.search("a").status, 200)
        self.assertEqual((len(calls), web.requests), (3, [{"q": ["a"]}, {"q": ["a"]}]))

    def test_service_contents_hold_no_database_access(self) -> None:
        for path in SERVICE_DIR.rglob("*.py"):
            text: str = path.read_text("utf-8")
            for word in ("mysql", "mariadb", "sqlite", "pymysql", "sqlalchemy"):
                self.assertNotIn(word, text.lower(), path)
