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
from pathlib import Path
from typing import Any, Final

REPOSITORY: Final[Path] = Path(__file__).resolve().parents[2]
SRC_DIR: Final[Path] = REPOSITORY / "src"
TESTS_SHOP_DIR: Final[Path] = Path(__file__).resolve().parent
CSV_PATH: Final[Path] = REPOSITORY / "migration" / "catalog_no_prices.csv"


def clean_env(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    env: dict[str, str] = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("HTZSHOP_")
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
