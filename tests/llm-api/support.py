from __future__ import annotations

import asyncio
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final, Self

REPOSITORY: Final[Path] = Path(__file__).resolve().parents[2]
SERVICE_DIR: Final[Path] = Path(os.environ.get("LLM_API_UNDER_TEST", REPOSITORY / "services" / "llm-api"))
ENDPOINT: Final[str] = "/api/products/agent-search"
START_SECONDS: Final[float] = 20.0

type Json = Any
type Answer = tuple[int, dict[str, str], bytes]


def clean_env(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(SERVICE_DIR),
        "PYTHONDONTWRITEBYTECODE": "1",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_CONFIG_FILE": "/dev/null",
        "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
        "AWS_REGION": "us-east-1",
        "BEDROCK_MODEL_ID": "test.model-v1:0",
    }
    env.update(overrides or {})
    return env


def isolate_process() -> None:
    environment: dict[str, str] = clean_env()
    os.environ.clear()
    os.environ.update(environment)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SERVICE_DIR))


isolate_process()


def json_answer(status: int, value: Json, headers: Mapping[str, str] | None = None) -> Answer:
    body: bytes = json.dumps(value, ensure_ascii=False).encode()
    return status, {"Content-Type": "application/json", **(headers or {})}, body


def found(*products: Json) -> Answer:
    return json_answer(200, {"status_code": 200, "status_text": "Found", "results": list(products)})


def web_api(*products: Json) -> Callable[[Json], Answer]:
    def answer(request: Json) -> Answer:
        terms: Json = request.get("q") if isinstance(request, dict) else None
        valid: bool = (
            isinstance(terms, list) and terms != [] and all(isinstance(term, str) for term in terms)
        )
        if not valid or set(request) != {"q"}:
            return json_answer(422, {"status_code": 422, "status_text": "Bad q", "results": []})
        return found(*products) if products else not_found()

    return answer


def not_found() -> Answer:
    return json_answer(404, {"status_code": 404, "status_text": "Not Found", "results": []})


def tool_answer(name: str, arguments: Json, use_id: str = "use-1") -> Answer:
    content: list[Json] = [{"toolUse": {"toolUseId": use_id, "name": name, "input": arguments}}]
    return llm_answer(content, "tool_use")


def llm_answer(content: Sequence[Json], stop_reason: str) -> Answer:
    return json_answer(
        200,
        {
            "output": {"message": {"role": "assistant", "content": list(content)}},
            "stopReason": stop_reason,
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        },
    )


def search_then_select(terms: Sequence[str], ids: Sequence[str]) -> Callable[[Json], Answer]:
    def answer(request: Json) -> Answer:
        if len(request["messages"]) == 1:
            return tool_answer("search_products", {"terms": list(terms)})
        return tool_answer("select_products", {"product_ids": list(ids)})

    return answer


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), OSError):
            super().handle_error(request, client_address)


@dataclass
class StandIn:
    answer: Callable[[Json], Answer]
    requests: list[Json] = field(default_factory=list)
    raw_requests: list[tuple[str, dict[str, str], bytes]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        outer: StandIn = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version: str = "HTTP/1.1"
            disable_nagle_algorithm: bool = True

            def do_POST(self) -> None:
                body: bytes = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                value: Json = json.loads(body)
                with outer._lock:
                    outer.requests.append(value)
                    outer.raw_requests.append((self.path, dict(self.headers), body))
                status, headers, content = outer.answer(value)
                try:
                    self.send_response(status)
                    for name, text in headers.items():
                        self.send_header(name, text)
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                except OSError:
                    self.close_connection = True

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server: ThreadingHTTPServer = QuietServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread: threading.Thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def json(self) -> Json:
        return json.loads(self.body)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Service:
    def __init__(
        self,
        llm_url: str,
        web_api_url: str,
        settings: Mapping[str, str] | None = None,
        limit_concurrency: int = 128,
    ) -> None:
        self.port: int = free_port()
        self._directory: Path = Path(tempfile.mkdtemp(prefix="llm-api-test-"))
        self._stdout: Path = self._directory / "stdout"
        self._stderr: Path = self._directory / "stderr"
        env: dict[str, str] = clean_env(
            {
                "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": llm_url,
                "WEB_API_BASE_URL": web_api_url,
                "LLM_API_CLIENT_RATE_PER_MINUTE": "6000",
                "LLM_API_CLIENT_RATE_BURST": "1000",
                "LLM_API_GLOBAL_RATE_PER_MINUTE": "6000",
                "LLM_API_GLOBAL_RATE_BURST": "1000",
                **(settings or {}),
            }
        )
        with self._stdout.open("wb") as out, self._stderr.open("wb") as err:
            self.process: subprocess.Popen[bytes] = subprocess.Popen(
                [
                    sys.executable, "-P", "-m", "uvicorn",
                    "--app-dir", str(SERVICE_DIR), "--factory", "llm_api.main:create",
                    "--host", "127.0.0.1", "--port", str(self.port), "--workers", "1",
                    "--http", "h11", "--ws", "none", "--no-proxy-headers",
                    "--no-server-header", "--no-access-log", "--log-level", "warning",
                    "--timeout-keep-alive", "5", "--limit-concurrency", str(limit_concurrency),
                    "--timeout-graceful-shutdown", "30",
                ],
                cwd=self._directory, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            )
        self._wait_until_listening()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def _wait_until_listening(self) -> None:
        end: float = time.monotonic() + START_SECONDS
        while time.monotonic() < end:
            if self.process.poll() is not None:
                break
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        errors: str = self.errors()
        self.stop()
        raise AssertionError(f"service did not start listening: {errors}")

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(10)
        shutil.rmtree(self._directory, ignore_errors=True)

    def request(
        self, method: str, path: str, body: bytes | None = None, headers: Mapping[str, str] | None = None
    ) -> Reply:
        connection: http.client.HTTPConnection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=40)
        try:
            connection.request(method, path, body, dict(headers or {}))
            response: http.client.HTTPResponse = connection.getresponse()
            names: dict[str, str] = {name.lower(): value for name, value in response.getheaders()}
            return Reply(response.status, names, response.read())
        finally:
            connection.close()

    def search(self, query: Json, headers: Mapping[str, str] | None = None) -> Reply:
        body: bytes = json.dumps({"q": query}, ensure_ascii=False).encode("utf-8", "surrogatepass")
        return self.request("POST", ENDPOINT, body, {"Content-Type": "application/json", **(headers or {})})

    def open_socket(self, timeout: float = 10.0) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout)

    def errors(self) -> str:
        return self._stderr.read_text("utf-8", "replace")

    def output(self) -> str:
        return self._stdout.read_text("utf-8", "replace")

    def log_lines(self, at_least: int = 0, timeout: float = 3.0) -> list[Json]:
        end: float = time.monotonic() + timeout
        while True:
            lines: list[str] = self.output().splitlines()
            if len(lines) >= at_least or time.monotonic() >= end:
                return [json.loads(line) for line in lines]
            time.sleep(0.02)


@dataclass
class AsgiReply:
    status: int | None
    headers: list[tuple[bytes, bytes]]
    body: bytes
    sent: list[dict[str, Any]]

    def header(self, name: str) -> list[str]:
        return [value.decode() for key, value in self.headers if key.decode().lower() == name.lower()]

    @property
    def json(self) -> Json:
        return json.loads(self.body)


def scope(
    method: str = "POST",
    path: str = ENDPOINT,
    headers: Sequence[tuple[str, str]] | None = None,
    client: tuple[str, int] | None = ("192.0.2.1", 40000),
) -> dict[str, Any]:
    fields: Sequence[tuple[str, str]] = headers if headers is not None else [
        ("Host", "localhost"), ("Content-Type", "application/json"),
    ]
    return {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in fields],
        "client": client, "server": ("127.0.0.1", 8000), "state": {},
    }


async def call(app: Any, body: bytes | None = None, **options: Any) -> AsgiReply:
    events: list[dict[str, Any]] = [{"type": "http.request", "body": body or b"", "more_body": False}]
    sent: list[dict[str, Any]] = []
    waiting: asyncio.Event = asyncio.Event()

    async def receive() -> dict[str, Any]:
        if events:
            return events.pop(0)
        await waiting.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope(**options), receive, send)
    waiting.set()
    start: dict[str, Any] | None = next((item for item in sent if item["type"] == "http.response.start"), None)
    content: bytes = b"".join(item.get("body", b"") for item in sent if item["type"] == "http.response.body")
    return AsgiReply(start["status"] if start else None, list(start["headers"]) if start else [], content, sent)
