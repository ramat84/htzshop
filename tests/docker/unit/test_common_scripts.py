from __future__ import annotations

import socket
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final

from unit.harness import RESERVED_PORT, Workspace, WorkspaceTestCase

HEADER: Final[str] = "  sl  local_address rem_address   st tx_queue rx_queue\n"


def row(port: int, state: str, address: str = "0100007F") -> str:
    return (
        f"   0: {address}:{port:04X} 00000000:0000 {state} 00000000:00000000 "
        "00:00000000 00000000  1000        0 1 1 0 100 0 0 10 0\n"
    )


class CheckListeningTests(WorkspaceTestCase):
    def check(self, port: str) -> subprocess.CompletedProcess[str]:
        script: Path = self.workspace.repository / "docker/common/check-listening"
        return self.workspace.run([script, port])

    def fixture(self, tcp: str | None, tcp6: str | None) -> None:
        directory: Path = self.workspace.root / "proc"
        directory.mkdir()
        for name, content in (("tcp", tcp), ("tcp6", tcp6)):
            if content is not None:
                (directory / name).write_text(HEADER + content)
        self.workspace.rewrite(
            "docker/common/check-listening", {"/proc/net/tcp": str(directory / "tcp")}
        )

    @unittest.skipUnless(Path("/proc/net/tcp").exists(), "needs a Linux /proc/net/tcp")
    def test_real_listener_is_found_and_not_connected_to(self) -> None:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", RESERVED_PORT))
            listener.listen(1)
            listener.setblocking(False)

            result: subprocess.CompletedProcess[str] = self.check(str(RESERVED_PORT))

            self.assert_status(result, 0)
            with self.assertRaises(BlockingIOError):
                listener.accept()

    @unittest.skipUnless(Path("/proc/net/tcp").exists(), "needs a Linux /proc/net/tcp")
    def test_closed_port_and_connected_client_port_are_not_listening(self) -> None:
        self.assert_status(self.check(str(RESERVED_PORT)), 1)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", RESERVED_PORT))
            listener.listen(1)
            with socket.create_connection(("127.0.0.1", RESERVED_PORT)) as client:
                port: int = client.getsockname()[1]

                self.assert_status(self.check(str(port)), 1)

    def test_fixture_states_ports_and_missing_files(self) -> None:
        cases: tuple[tuple[str | None, str | None, str, int], ...] = (
            (row(8080, "0A"), None, "8080", 0),
            (None, row(8080, "0A", "0" * 32), "8080", 0),
            (row(8080, "01"), None, "8080", 1),
            (row(8080, "06"), row(8080, "01", "0" * 32), "8080", 1),
            (row(8080, "0A"), None, "80", 1),
            (row(80, "0A"), None, "8080", 1),
            (row(0x0E11, "0A"), None, str(0x0E10), 1),
            (row(0x0E10, "0A"), None, str(0x0E10), 0),
            (None, None, "8080", 1),
            ("", "", "8080", 1),
            (row(1, "0A") + row(3306, "0A"), None, "3306", 0),
        )
        for tcp, tcp6, port, expected in cases:
            with self.subTest(tcp=tcp, tcp6=tcp6, port=port):
                workspace: Workspace = self.new_workspace()
                self.workspace = workspace
                self.fixture(tcp, tcp6)

                self.assert_status(self.check(port), expected)

    def test_missing_or_invalid_port_argument_fails(self) -> None:
        script: Path = self.workspace.repository / "docker/common/check-listening"
        self.assertNotEqual(0, self.workspace.run([script]).returncode)
        self.assertNotEqual(0, self.workspace.run([script, "http"]).returncode)


class HttpHealthProbeTests(WorkspaceTestCase):
    def test_probe_checks_health_route_and_host_and_requires_http_200(self) -> None:
        requests: list[tuple[str, str | None]] = []

        class HealthHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                requests.append((self.path, self.headers.get("Host")))
                status = 200 if self.headers.get("Host") == "website-api" else 503
                self.send_response(status)
                self.end_headers()

        with ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler) as server:
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                for host, expected in (("website-api", 0), ("invalid-host", 1)):
                    with self.subTest(host=host):
                        result = self.workspace.run([
                            self.workspace.tools / "python3",
                            self.workspace.repository / "docker/common/check-http",
                            str(server.server_port),
                            host,
                        ])
                        self.assert_status(result, expected)
            finally:
                server.shutdown()
                server_thread.join(timeout=5)
        self.assertEqual([("/healthz", "website-api"), ("/healthz", "invalid-host")], requests)
