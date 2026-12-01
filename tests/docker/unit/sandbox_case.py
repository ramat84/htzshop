from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Final

from unit.harness import Call, WorkspaceTestCase

SCRIPT: Final[str] = "start-sandbox.sh"
NAME: Final[str] = "htzshop"
MARKER: Final[str] = ".htzshop-sandbox"
RECORD: Final[str] = ".htzshop-published"
DEFAULT_SPECIFICATION: Final[str] = "127.0.0.1:8080:8080/tcp4"
DEFAULT_TEMPLATE: Final[str] = (
    "docker.io/sbx/shell-docker-image@sha256:"
    "971ede1d6836965d8f852ab235e1b6cde766984e70a740c150dfce9d4bb91b38"
)


class SandboxTestCase(WorkspaceTestCase):
    secret: str

    def setUp(self) -> None:
        super().setUp()
        self.workspace.install_sandbox()
        self.secret = self.workspace.write_secret()

    def start(
        self, *arguments: str, environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.workspace.script(SCRIPT, *arguments, environment=environment)

    def home(self, name: str = NAME) -> Path:
        return self.workspace.sandboxes / name / "home"

    def existing_sandbox(self, name: str = NAME, *, marked: bool = True) -> Path:
        home: Path = self.home(name)
        home.mkdir(parents=True)
        if marked:
            (home / MARKER).touch()
        return home

    def sbx_commands(self) -> list[list[str]]:
        return [call.arguments[1:] for call in self.workspace.calls("sbx")]

    def sbx_verbs(self) -> list[str]:
        return [command[0] for command in self.sbx_commands()]

    def port_commands(self) -> list[list[str]]:
        return [command[1:] for command in self.sbx_commands() if command[0] == "port"]

    def published(self) -> list[list[str]]:
        state: Path = self.workspace.state / "published.json"
        if not state.exists():
            return []
        entries: list[list[str]] = json.loads(state.read_text())
        return entries

    def inner_calls(self, subcommand: str) -> list[Call]:
        return [
            call
            for call in self.workspace.calls("inner-docker")
            if call.arguments[:1] == ["compose"] and subcommand in call.arguments
        ]

    def inner_up(self) -> Call:
        calls: list[Call] = self.inner_calls("up")
        self.assertEqual(1, len(calls), f"expected one compose up inside, got {len(calls)}")
        return calls[0]

    def assert_nothing_created(self) -> None:
        self.assertEqual(
            [],
            [verb for verb in self.sbx_verbs() if verb != "ls"],
            "expected no sandbox command besides the prerequisite listing",
        )
        self.assertEqual([], self.workspace.calls("inner-docker"))

    def assert_not_started(self) -> None:
        self.assertEqual([], self.inner_calls("up"), "expected no compose up inside")
        self.assertEqual([], self.port_commands(), "expected no port change")
        self.assertEqual([], self.published(), "expected nothing published")


def process_alive(pid: int) -> bool:
    try:
        stat: str = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[0] != "Z"


class BoundedCallTestCase(SandboxTestCase):
    BOUNDS: Final[dict[str, str]] = {
        "bounded 30 sbx": "bounded 1 sbx",
        "bounded 15 sbx": "bounded 1 sbx",
        "SECONDS + 120": "SECONDS + 3",
        "left < 5 ? left : 5": "left < 1 ? left : 1",
    }
    SLACK: Final[float] = 8

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.kill_recorded)

    def recorded(self) -> list[int]:
        pids: Path = self.workspace.state / "pids"
        if not pids.exists():
            return []
        return [int(line) for line in pids.read_text().split()]

    def survivors(self) -> list[int]:
        return [pid for pid in self.recorded() if process_alive(pid)]

    def kill_recorded(self) -> None:
        for pid in self.survivors():
            try:
                cmdline: str = Path(f"/proc/{pid}/cmdline").read_text()
            except OSError:
                continue
            if str(self.workspace.state) in cmdline:
                os.kill(pid, signal.SIGKILL)

    def shorten_bounds(self) -> None:
        self.workspace.rewrite("scripts/start-sandbox.sh", self.BOUNDS)

    def stall(self, match: str, mode: str) -> None:
        self.workspace.configure(sbx={"stalls": [{"match": match, "mode": mode}]})

    def assert_no_survivors(self) -> None:
        deadline: float = time.monotonic() + 3
        while self.survivors() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(
            [], self.survivors(), "expected no descendant of a bounded call to survive"
        )

    def run_limited(
        self, *arguments: str, environment: dict[str, str] | None = None
    ) -> tuple[subprocess.CompletedProcess[str], float]:
        started: float = time.monotonic()
        try:
            result: subprocess.CompletedProcess[str] = self.workspace.run(
                [self.workspace.repository / "scripts" / SCRIPT, *arguments],
                environment,
                timeout=15,
            )
        except subprocess.TimeoutExpired:
            self.fail("expected the script to end by itself, it was still running after 15 s")
        return result, time.monotonic() - started
