from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, Final

REPOSITORY: Final[Path] = Path(__file__).resolve().parents[2]
SRC_DIR: Final[Path] = REPOSITORY / "src"
TESTS_SHOP_DIR: Final[Path] = Path(__file__).resolve().parent


def clean_env(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    env: dict[str, str] = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("HTZSHOP_") and key != "LLM_API_BASE_URL"
    }
    if overrides:
        env.update(overrides)
    return env


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        address: tuple[str, int] = sock.getsockname()
        return address[1]


def run_cmd(
    args: Sequence[str],
    *,
    cwd: Path = REPOSITORY,
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        cwd=cwd,
        env=dict(env) if env is not None else clean_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def http_get(
    url: str,
    *,
    follow_redirects: bool = False,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], str]:
    opener = (
        urllib.request.build_opener()
        if follow_redirects
        else urllib.request.build_opener(_NoRedirectHandler())
    )
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, headers, body
    except urllib.error.HTTPError as err:
        with err:
            headers = {k.lower(): v for k, v in err.headers.items()}
            body = err.read().decode("utf-8", errors="replace")
            return err.code, headers, body


def extract_initial_data(html: str) -> dict[str, Any]:
    match = re.search(
        r'<script id="initial-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if match is None:
        raise AssertionError("Missing #initial-data JSON script tag in HTML response")
    return dict(json.loads(match.group(1)))


class PhpServer:
    def __init__(
        self,
        env_overrides: Mapping[str, str] | None = None,
        port: int | None = None,
    ) -> None:
        self.port: int = port if port is not None else free_port()
        self.env: dict[str, str] = clean_env(env_overrides)
        self.base_url: str = f"http://127.0.0.1:{self.port}"
        self._proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> PhpServer:
        self._proc = subprocess.Popen(
            ["php", "-S", f"127.0.0.1:{self.port}", "src/index.php"],
            cwd=REPOSITORY,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                stderr = self._proc.stderr.read() if self._proc.stderr else ""
                raise RuntimeError(f"PHP server exited prematurely: {stderr}")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.05)
        self.stop()
        raise TimeoutError(f"PHP server failed to listen on port {self.port}")

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def stop(self) -> str:
        if self._proc is None:
            return ""
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=5.0)
        stderr = self._proc.stderr.read() if self._proc.stderr else ""
        if self._proc.stdout:
            self._proc.stdout.close()
        if self._proc.stderr:
            self._proc.stderr.close()
        self._proc = None
        return stderr


@dataclass(frozen=True)
class AgentReply:
    status: int
    body: bytes
    media_type: str = "application/json"
    headers: tuple[tuple[str, str], ...] = ()


def agent_reply(
    products: list[dict[str, Any]],
    status: int = 200,
    *,
    text: str | None = None,
    message: Any = None,
) -> AgentReply:
    status_text = {
        200: "נמצאו תוצאות",
        400: "החיפוש לא מתאים: כאן אפשר לחפש מוצרים בלבד.",
        404: "לא נמצאו תוצאות: אין מוצרים שמתאימים לחיפוש.",
    }
    envelope: dict[str, Any] = {
        "status_code": status,
        "status_text": text if text is not None else status_text.get(status, "fixture failure"),
    }
    if message is not None:
        envelope["message"] = message
    envelope["results"] = products
    body = json.dumps(envelope, ensure_ascii=False).encode()
    return AgentReply(status, body)


class AgentServer:
    def __init__(self, reply: AgentReply) -> None:
        self.reply = reply
        self.requests: list[tuple[str, str, str, Any]] = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                media_type = self.headers.get("Content-Type", "")
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                fixture.requests.append(("POST", self.path, media_type, json.loads(body)))
                response = fixture.reply
                self.send_response(response.status)
                self.send_header("Content-Type", response.media_type)
                self.send_header("Content-Length", str(len(response.body)))
                for key, value in response.headers:
                    self.send_header(key, value)
                self.end_headers()
                try:
                    self.wfile.write(response.body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> AgentServer:
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
