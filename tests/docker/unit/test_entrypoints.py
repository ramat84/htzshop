from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import Call, Workspace, WorkspaceTestCase

ARGUMENTS: Final[list[str]] = ["mariadbd", "with space", "$(touch pwned)", "*", ""]


class EntrypointCase(WorkspaceTestCase):
    def run_entrypoint(
        self, path: str, tool: str, environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.workspace.install_shim(tool)
        return self.workspace.run(
            [self.workspace.repository / path, *ARGUMENTS], environment
        )

    def assert_exec(self, tool: str) -> None:
        calls: list[Call] = self.workspace.calls(tool)
        expected: list[str] = ARGUMENTS if tool == "docker-entrypoint.sh" else ARGUMENTS[1:]
        self.assertEqual([expected], [c.arguments for c in calls])
        self.assertFalse((self.workspace.repository / "pwned").exists())

    def assert_refused(
        self, result: subprocess.CompletedProcess[str], tool: str, message: str
    ) -> None:
        self.assert_status(result, 1)
        self.assertEqual(message, result.stderr.strip())
        self.assertEqual("", result.stdout)
        self.assertEqual([], self.workspace.calls(tool))


class DbEntrypointTests(EntrypointCase):
    MESSAGE: Final[str] = (
        "error: missing required secret db_root_password "
        "(MARIADB_ROOT_PASSWORD_FILE or MARIADB_ROOT_PASSWORD)"
    )

    def db(self, environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return self.run_entrypoint("docker/db/entrypoint", "docker-entrypoint.sh", environment)

    def test_password_variable_or_readable_file_starts_the_official_entrypoint(self) -> None:
        file: Path = self.workspace.write_file("secret", "value")
        for environment in (
            {"MARIADB_ROOT_PASSWORD": "value"},
            {"MARIADB_ROOT_PASSWORD_FILE": str(file)},
            {"MARIADB_ROOT_PASSWORD": "x", "MARIADB_ROOT_PASSWORD_FILE": "/nonexistent"},
            {"MARIADB_ROOT_PASSWORD": "", "MARIADB_ROOT_PASSWORD_FILE": str(file)},
        ):
            with self.subTest(environment=sorted(environment)):
                self.workspace.forget_calls()

                result: subprocess.CompletedProcess[str] = self.db(environment)

                self.assert_status(result, 0)
                self.assert_exec("docker-entrypoint.sh")

    def test_missing_or_unusable_secret_exits_1_naming_it(self) -> None:
        empty: Path = self.workspace.write_file("empty", "")
        directory: Path = self.workspace.root / "dir"
        directory.mkdir()
        cases: dict[str, dict[str, str]] = {
            "nothing": {},
            "empty password": {"MARIADB_ROOT_PASSWORD": ""},
            "empty file": {"MARIADB_ROOT_PASSWORD_FILE": str(empty)},
            "directory": {"MARIADB_ROOT_PASSWORD_FILE": str(directory)},
            "absent file": {"MARIADB_ROOT_PASSWORD_FILE": "/nonexistent/secret"},
            "empty path": {"MARIADB_ROOT_PASSWORD_FILE": ""},
        }
        for label, environment in cases.items():
            with self.subTest(case=label):
                self.assert_refused(self.db(environment), "docker-entrypoint.sh", self.MESSAGE)

    @unittest.skipIf(os.geteuid() == 0, "root can read a file of mode 000")
    def test_unreadable_secret_exits_1(self) -> None:
        file: Path = self.workspace.write_file("secret", "value")
        file.chmod(0)

        self.assert_refused(
            self.db({"MARIADB_ROOT_PASSWORD_FILE": str(file)}),
            "docker-entrypoint.sh",
            self.MESSAGE,
        )

    def test_secret_value_is_never_printed(self) -> None:
        file: Path = self.workspace.write_file("secret", "topsecretvalue")

        result: subprocess.CompletedProcess[str] = self.db(
            {"MARIADB_ROOT_PASSWORD_FILE": str(file), "MARIADB_ROOT_PASSWORD": "topsecretvalue2"}
        )

        self.assertNotIn("topsecretvalue", result.stdout + result.stderr)

    def test_official_entrypoint_status_is_returned(self) -> None:
        self.workspace.configure(**{"docker-entrypoint.sh": {"status": 42}})

        self.assert_status(self.db({"MARIADB_ROOT_PASSWORD": "x"}), 42)


class LlmEntrypointTests(EntrypointCase):
    def llm(
        self,
        environment: dict[str, str],
        release: str = "6.0.0",
        resolver: str = "nameserver 192.0.2.1\n",
    ) -> subprocess.CompletedProcess[str]:
        self.workspace.install_shim("uname")
        self.workspace.configure(uname={"release": release})
        resolv: Path = self.workspace.write_file("resolv", resolver)
        script: Path = self.workspace.repository / "docker/llm-api/entrypoint"
        if "/etc/resolv.conf" in script.read_text():
            self.workspace.rewrite("docker/llm-api/entrypoint", {"/etc/resolv.conf": str(resolv)})
        settings: dict[str, str] = {"AWS_REGION": "r", "BEDROCK_MODEL_ID": "m", **environment}
        return self.run_entrypoint("docker/llm-api/entrypoint", "mariadbd", settings)

    def refused(self, result: subprocess.CompletedProcess[str], name: str) -> None:
        self.assert_refused(result, "mariadbd", f"error: missing required setting {name}")

    def test_complete_settings_run_the_command(self) -> None:
        self.assert_status(self.llm({}), 0)
        self.assert_exec("mariadbd")

    def test_missing_or_empty_region_and_model_are_named(self) -> None:
        for name in ("AWS_REGION", "BEDROCK_MODEL_ID"):
            for value in ("", None):
                with self.subTest(name=name, value=value):
                    workspace: Workspace = self.new_workspace()
                    self.workspace = workspace
                    environment: dict[str, str] = {name: ""}
                    if value is None:
                        result: subprocess.CompletedProcess[str] = self.llm_without(name)
                    else:
                        result: subprocess.CompletedProcess[str] = self.llm(environment)
                    self.refused(result, name)

    def llm_without(self, name: str) -> subprocess.CompletedProcess[str]:
        self.workspace.install_shim("mariadbd")
        script: Path = self.workspace.repository / "docker/llm-api/entrypoint"
        environment: dict[str, str] = {"AWS_REGION": "r", "BEDROCK_MODEL_ID": "m"}
        del environment[name]
        return subprocess.run(
            [str(script), *ARGUMENTS],
            env={"PATH": self.workspace.environment()["PATH"], **environment},
            capture_output=True, text=True, check=False, timeout=30,
        )

    def test_region_is_reported_before_model(self) -> None:
        self.refused(self.llm({"AWS_REGION": "", "BEDROCK_MODEL_ID": ""}), "AWS_REGION")

    def test_gvisor_with_engine_resolver_and_no_endpoint_names_the_resolver_setting(self) -> None:
        for endpoint in ({}, {"AWS_ENDPOINT_URL_BEDROCK_RUNTIME": ""}):
            with self.subTest(endpoint=endpoint):
                self.workspace.forget_calls()
                result: subprocess.CompletedProcess[str] = self.llm(
                    endpoint,
                    release="4.4.0-gvisor",
                    resolver="nameserver 127.0.0.11\noptions ndots:0\n",
                )

                self.refused(result, "LLM_API_RESOLV_CONF")

    def test_resolver_check_does_not_apply_elsewhere(self) -> None:
        engine: str = "nameserver 127.0.0.11\n"
        cases: tuple[tuple[dict[str, str], str, str], ...] = (
            (
                {"AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "http://aws-emulator:4566"},
                "4.4.0-gvisor",
                engine,
            ),
            ({}, "6.1.0-generic", engine),
            ({}, "4.4.0-gvisor", "nameserver 192.0.2.1\n"),
            ({}, "4.4.0-gvisor", "# nameserver 127.0.0.11\n"),
            ({}, "4.4.0-gvisor", "nameserver 127.0.0.110\n"),
        )
        for environment, release, resolver in cases:
            with self.subTest(environment=environment, release=release, resolver=resolver):
                self.workspace.forget_calls()

                self.assert_status(self.llm(environment, release, resolver), 0)
                self.assert_exec("mariadbd")


class EmulatorEntrypointTests(EntrypointCase):
    def emulator(self, environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return self.run_entrypoint("docker/aws-emulator/entrypoint", "mariadbd", environment)

    def test_dev_marker_runs_the_command(self) -> None:
        self.assert_status(self.emulator({"DEV_MODE_CHECK": "dev/true"}), 0)
        self.assert_exec("mariadbd")

    def test_anything_else_is_refused(self) -> None:
        message: str = (
            "error: aws-emulator runs only in dev mode; "
            "start with --env-file docker/modes/dev.env"
        )
        values: tuple[str | None, ...] = (
            None, "", "/false", "dev/false", "dev/", "/true", "dev/true ", " dev/true",
            "DEV/TRUE", "dev,x/true", "default/true", "dev/true\nx",
        )
        for value in values:
            with self.subTest(value=value):
                self.workspace.forget_calls()
                environment: dict[str, str] = {} if value is None else {"DEV_MODE_CHECK": value}

                self.assert_refused(self.emulator(environment), "mariadbd", message)


if __name__ == "__main__":
    unittest.main()
