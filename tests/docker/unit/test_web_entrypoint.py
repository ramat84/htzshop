from __future__ import annotations

import selectors
import shutil
import signal
import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import Call, WorkspaceTestCase, wait_until

OCTETS: Final[str] = "0.0.0.0"


class WebEntrypointTests(WorkspaceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tmp: Path = self.workspace.root / "web-tmp"
        self.tmp.mkdir()
        self.etc: Path = self.workspace.root / "web-etc"
        self.etc.mkdir()
        self.template: Path = self.etc / "nginx.conf.template"
        source: Path = self.workspace.repository / "docker/web/nginx.conf.template"
        self.template.write_text(source.read_text())
        self.workspace.rewrite(
            "docker/web/entrypoint", {"/tmp/": f"{self.tmp}/", "/etc/web/": f"{self.etc}/"}
        )
        self.workspace.install_shim("php-fpm")
        self.workspace.install_shim("nginx")
        (self.workspace.tools / "sed").symlink_to(shutil.which("sed") or "/usr/bin/sed")
        wget = self.workspace.shims / "wget"
        wget.write_text(
            '#!/bin/sh\n'
            'touch "$PROBE_ATTEMPTED"\n'
            'test -f "$PROBE_READY"\n'
        )
        wget.chmod(0o755)
        self.script: Path = self.workspace.repository / "docker/web/entrypoint"

    def run_script(self, listen: str | None) -> subprocess.CompletedProcess[str]:
        environment: dict[str, str] = {} if listen is None else {"LISTEN_ADDRESSES": listen}
        return self.workspace.run([self.script], environment)

    def start(self, listen: str | None = None) -> subprocess.Popen[str]:
        environment = {
            "PROBE_ATTEMPTED": str(self.tmp / "probe-attempted"),
            "PROBE_READY": str(self.tmp / "probe-ready"),
        }
        if listen is not None:
            environment["LISTEN_ADDRESSES"] = listen
        process: subprocess.Popen[str] = self.workspace.start_process([self.script], environment)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        wait_until(
            lambda: len(self.workspace.calls("nginx")) == 1
            and len(self.workspace.calls("php-fpm")) == 1,
            "both servers started",
        )
        return process

    def rendered(self) -> list[str]:
        return (self.tmp / "nginx.conf").read_text().splitlines()

    def test_ready_banner_waits_for_successful_http_probe(self) -> None:
        process = self.start()
        wait_until((self.tmp / "probe-attempted").exists, "first readiness probe")
        self.assertIsNotNone(process.stdout)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            self.assertEqual([], selector.select(timeout=0))
            (self.tmp / "probe-ready").touch()
            self.assertTrue(selector.select(timeout=5))

        process.send_signal(signal.SIGTERM)
        stdout, _ = process.communicate(timeout=10)
        self.assertEqual(1, stdout.count("HTZSHOP IS READY"))

    def test_invalid_listen_addresses_exit_1_and_start_nothing(self) -> None:
        values: tuple[str, ...] = (
            "localhost", "10.0.0.256", "10.0.0.1:8080", "10.0.0.1,10.0.0.2", "::1", "10.0.0",
            "10.0.0.1.1", "10.0.0.1;", "$(touch pwned)", "10.0.0.1 { }", "10.0.0.1\n10.0.0.2",
            "a" * 5000, "שלום", "01.2.3.4", "-1.0.0.0",
        )
        for value in values:
            with self.subTest(value=value[:30]):
                result: subprocess.CompletedProcess[str] = self.run_script(value)

                self.assert_status(result, 1)
                self.assertEqual("error: invalid setting LISTEN_ADDRESSES", result.stderr.strip())
                started: list[Call] = [
                    *self.workspace.calls("nginx"),
                    *self.workspace.calls("php-fpm"),
                ]
                self.assertEqual([], started)
                self.assertFalse((self.tmp / "nginx.conf").exists())
                self.assertFalse((self.workspace.repository / "pwned").exists())

    def test_listen_lines_replace_the_placeholder_and_nothing_else_changes(self) -> None:
        cases: tuple[tuple[str | None, list[str]], ...] = (
            (None, ["0.0.0.0"]),
            ("", ["0.0.0.0"]),
            ("10.241.1.10", ["10.241.1.10"]),
            ("10.241.3.12 10.241.5.12", ["10.241.3.12", "10.241.5.12"]),
            ("1.2.3.4   255.255.255.255", ["1.2.3.4", "255.255.255.255"]),
        )
        template: list[str] = self.template.read_text().splitlines()
        index: int = template.index("        __LISTEN__")
        for listen, addresses in cases:
            with self.subTest(listen=listen):
                self.workspace.forget_calls()
                process: subprocess.Popen[str] = self.start(listen)

                expected: list[str] = [
                    *template[:index],
                    *(f"        listen {address}:8080;" for address in addresses),
                    *template[index + 1:],
                ]
                self.assertEqual(expected, self.rendered())
                process.send_signal(signal.SIGTERM)
                process.communicate(timeout=10)
                for tool in ("nginx", "php-fpm"):
                    (self.workspace.state / f"terminated-{tool}").unlink(missing_ok=True)

    def test_servers_start_with_the_documented_arguments(self) -> None:
        process: subprocess.Popen[str] = self.start()

        self.assertEqual(
            ["--nodaemonize", "--fpm-config", f"{self.etc}/php-fpm.conf"],
            self.workspace.calls("php-fpm")[0].arguments,
        )
        self.assertEqual(
            ["-e", "/dev/stderr", "-c", f"{self.tmp}/nginx.conf", "-g", "daemon off;"],
            self.workspace.calls("nginx")[0].arguments,
        )
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=10)

    def test_stop_signals_terminate_both_servers_and_exit_0(self) -> None:
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
            with self.subTest(signal=number.name):
                self.workspace = self.new_workspace()
                self.setUp_again()
                process: subprocess.Popen[str] = self.start()

                process.send_signal(number)

                self.assertEqual(0, process.wait(timeout=10))
                for tool in ("nginx", "php-fpm"):
                    marker: Path = self.workspace.state / f"terminated-{tool}"
                    wait_until(marker.exists, f"{tool} terminated")

    def setUp_again(self) -> None:
        self.setUp()

    def test_exit_of_either_server_ends_the_container_with_status_1(self) -> None:
        for dying in ("nginx", "php-fpm"):
            for status in (0, 3, 70):
                with self.subTest(server=dying, status=status):
                    self.setUp_again()
                    process: subprocess.Popen[str] = self.start()

                    (self.workspace.state / f"exit-{dying}").write_text(str(status))

                    self.assertEqual(1, process.wait(timeout=10))
                    other: str = "php-fpm" if dying == "nginx" else "nginx"
                    marker: Path = self.workspace.state / f"terminated-{other}"
                    wait_until(marker.exists, "other server terminated")
                    expected: str = f"web: a server process exited (status {status})"
                    self.assertIn(expected, process.communicate()[1])


if __name__ == "__main__":
    unittest.main()
