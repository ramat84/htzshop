from __future__ import annotations

import unittest
from pathlib import Path
from subprocess import CompletedProcess
from typing import Final

import support
from sanity import harness

ABSENT_RUNTIME: Final[str] = "htzt-sanity-absent"
SECRET_MESSAGE: Final[str] = (
    "error: missing required secret db_root_password "
    "(MARIADB_ROOT_PASSWORD_FILE or MARIADB_ROOT_PASSWORD)"
)


class FailingStartTestCase(unittest.TestCase):
    def new_stack(self, runtime: str | None = None) -> support.Stack:
        stack: support.Stack = support.Stack(
            harness.PROJECT, harness.SUBNET_PREFIX, harness.WEB_PORT, runtime=runtime
        )
        self.addCleanup(stack.destroy)
        stack.down()
        return stack

    def start(
        self, stack: support.Stack, *arguments: str
    ) -> CompletedProcess[str]:
        return stack.compose(
            "up", "--build", "--wait", "--wait-timeout", "120", *arguments,
            timeout=900,
        )

    def assert_nothing_runs(self, stack: support.Stack) -> None:
        running: list[str] = harness.project_containers(
            stack.project, running_only=True
        )
        self.assertEqual(running, [], "expected no running container")


class MissingSecretTest(FailingStartTestCase):
    def secret_file(self, stack: support.Stack) -> Path:
        return stack.secrets_directory / "db_root_password"

    def test_plain_compose_with_a_missing_secret_file_fails_naming_it(self) -> None:
        stack: support.Stack = self.new_stack()
        self.secret_file(stack).unlink()
        result: CompletedProcess[str] = self.start(stack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("db_root_password", result.stdout + result.stderr)
        self.assert_nothing_runs(stack)
        self.assertFalse(
            self.secret_file(stack).exists(), "expected no secret path to be created"
        )

    def test_plain_compose_with_an_empty_secret_fails_and_db_names_it(self) -> None:
        stack: support.Stack = self.new_stack()
        self.secret_file(stack).chmod(0o644)
        self.secret_file(stack).write_bytes(b"")
        self.secret_file(stack).chmod(0o444)
        result: CompletedProcess[str] = self.start(stack)
        self.assertNotEqual(result.returncode, 0)
        logs: str = stack.compose("logs", "--no-color", "db", check=True).stdout
        self.assertIn(SECRET_MESSAGE, logs)
        health: str = stack.inspect("db")["State"]["Health"]["Status"]
        self.assertNotEqual(health, "healthy")
        for dependent in ("web", "website-api", "llm-api"):
            self.assertNotIn(
                f"{stack.project}-{dependent}-1",
                harness.project_containers(stack.project, running_only=True),
            )

    def test_db_with_an_empty_secret_initialises_no_storage(self) -> None:
        stack: support.Stack = self.new_stack()
        self.secret_file(stack).chmod(0o644)
        self.secret_file(stack).write_bytes(b"")
        self.secret_file(stack).chmod(0o444)
        result: CompletedProcess[str] = self.start(stack, "db")
        self.assertNotEqual(result.returncode, 0)
        image: str = harness.image_names(stack)["db"]
        listing: CompletedProcess[str] = support.run(
            [
                "docker",
                "run",
                "--rm",
                "--runtime",
                stack.runtime,
                "--network",
                "none",
                "--volume",
                f"{stack.project}_db-data:/inspected:ro",
                "--entrypoint",
                "find",
                image,
                "/inspected",
                "-mindepth",
                "1",
            ],
            check=True,
        )
        self.assertEqual(listing.stdout.split(), [])


class UnavailableRuntimeTest(FailingStartTestCase):
    def test_plain_compose_with_a_runtime_the_engine_lacks_runs_nothing(self) -> None:
        self.assertNotIn(ABSENT_RUNTIME, support.engine_runtimes())
        stack: support.Stack = self.new_stack(ABSENT_RUNTIME)
        result: CompletedProcess[str] = self.start(stack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(ABSENT_RUNTIME, result.stdout + result.stderr)
        self.assert_nothing_runs(stack)

    def test_plain_compose_default_runtime_without_runsc_runs_nothing(self) -> None:
        if "runsc" in support.engine_runtimes():
            self.skipTest("the engine lists runsc, so the default runtime exists")
        stack: support.Stack = self.new_stack()
        del stack.settings["CONTAINER_RUNTIME"]
        result: CompletedProcess[str] = self.start(stack)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("runsc", result.stdout + result.stderr)
        self.assert_nothing_runs(stack)
