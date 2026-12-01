from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Final

from unit.harness import Call, WorkspaceTestCase, require_compose

DEV_FILE: Final[str] = "docker/modes/dev.env"
DEV_ARGUMENTS: Final[list[str]] = ["--env-file", DEV_FILE]
DOTENV_ARGUMENTS: Final[list[str]] = ["--env-file", ".env"]
REQUIRED: Final[dict[str, str]] = {
    "AWS_REGION": "eu-west-1",
    "BEDROCK_MODEL_ID": "amazon.nova-lite-v1:0",
}
LINE_NONE: Final[str] = "sandbox: none (CONTAINER_RUNTIME=runc was set explicitly)"
LINE_GVISOR: Final[str] = "sandbox: gvisor (runtime runsc)"
LINE_FALLBACK: Final[str] = "sandbox: runtime runsc not available, trying Docker Sandboxes"


class StartTestCase(WorkspaceTestCase):
    secret: str

    def setUp(self) -> None:
        require_compose()
        super().setUp()
        self.workspace.install_docker()
        self.stub: Path = self.workspace.install_shim(
            "sandbox-stub", self.workspace.repository / "scripts" / "start-sandbox.sh"
        )
        self.secret = self.workspace.write_secret()

    def engine(self, *runtimes: str, status: int = 0) -> None:
        self.workspace.configure(docker={"runtimes": list(runtimes), "info_status": status})

    def start(
        self,
        *arguments: str,
        environment: dict[str, str] | None = None,
        directory: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.workspace.script(
            "start.sh", *arguments, environment=environment, directory=directory
        )

    def only_call(self, subcommand: str) -> Call:
        calls: list[Call] = self.workspace.engine_calls(subcommand)
        self.assertEqual(1, len(calls), f"expected one compose {subcommand}, got {calls}")
        return calls[0]

    def sandbox_call(self) -> Call:
        calls: list[Call] = self.workspace.calls("sandbox-stub")
        self.assertEqual(1, len(calls), f"expected one start-sandbox.sh run, got {len(calls)}")
        return calls[0]

    def assert_no_host_start(self) -> None:
        self.assertEqual([], self.workspace.engine_calls("up"), "expected no compose up")
        self.assertEqual([], self.workspace.engine_calls("down"), "expected no compose down")

    def assert_nothing_started(self) -> None:
        self.assert_no_host_start()
        self.assertEqual([], self.workspace.calls("sandbox-stub"), "expected no sandbox start")

    def assert_rejected(
        self, result: subprocess.CompletedProcess[str], *names: str
    ) -> None:
        self.assert_status(result, 2)
        errors: list[str] = [
            line for line in result.stderr.splitlines() if line.startswith("error: ")
        ]
        self.assertEqual(1, len(errors), f"expected one error line, got:\n{result.stderr}")
        for name in names:
            self.assertIn(name, errors[0])
        self.assert_nothing_started()
        self.assertNotIn("sandbox:", result.stdout)
        self.assertNotIn(self.secret, result.stdout + result.stderr)
