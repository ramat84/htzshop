from __future__ import annotations

import json
import stat
import subprocess
import unittest
from pathlib import Path
from typing import Any, Final

from unit.harness import SECRET_NAME, Call, require_compose
from unit.sandbox_case import (
    DEFAULT_SPECIFICATION,
    MARKER,
    NAME,
    RECORD,
    SandboxTestCase,
)

UP: Final[list[str]] = [
    "compose", "--env-file", ".env", "up", "--build", "--wait", "--wait-timeout", "360",
]
DOWN: Final[list[str]] = [*UP[:3], "down", "--remove-orphans"]
HOSTILE_ARGUMENTS: Final[list[str]] = [
    "--wait-timeout",
    "600",
    "with space",
    "$(touch pwned)",
    "`touch pwned`",
    "'single' \"double\"",
    "a;b&&c|d",
    "$HOME",
    "*",
    "",
    "line\nbreak",
    "--dev",
    "\u05e9\u05dc\u05d5\u05dd mixed",
]


class SuccessfulStartTestCase(SandboxTestCase):
    def succeed(
        self, *arguments: str, environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        result: subprocess.CompletedProcess[str] = self.start(
            *arguments, environment=environment
        )
        self.assert_status(result, 0)
        return result

    def project(self) -> Path:
        return self.home() / "htzshop"


class CallTests(SuccessfulStartTestCase):
    def test_every_sbx_call_disables_input(self) -> None:
        self.succeed()
        self.succeed("--dev")

        calls: list[Call] = self.workspace.calls("sbx")
        self.assertTrue(calls)
        for call in calls:
            self.assertEqual("--no-input", call.arguments[0], call.arguments)

    def test_no_sign_in_policy_removal_or_stop_command_is_run(self) -> None:
        self.succeed()

        self.assertEqual(
            set(), set(self.sbx_verbs()) - {"ls", "create", "run", "exec", "port"}
        )

    def test_steps_run_in_the_documented_order(self) -> None:
        self.succeed()

        steps: list[str] = []
        for command in self.sbx_commands():
            if command[0] != "exec":
                steps.append(" ".join(command[:2]))
        self.assertEqual(
            ["ls -q", "create --name", "run --detach", "port unpublish", "port publish"],
            steps,
        )
        commands: list[str] = [" ".join(command) for command in self.sbx_commands()]
        up: int = next(i for i, text in enumerate(commands) if "up --build --wait" in text)
        publish: int = next(i for i, text in enumerate(commands) if "port publish" in text)
        secret: int = next(i for i, text in enumerate(commands) if SECRET_NAME in text)
        self.assertLess(secret, up)
        self.assertLess(up, publish)

    def test_start_runs_from_any_directory(self) -> None:
        result: subprocess.CompletedProcess[str] = self.workspace.script(
            "start-sandbox.sh", directory=self.workspace.home
        )

        self.assert_status(result, 0)
        self.assertIn("Dockerfile", self.inner_up().files)


class CopyTests(SuccessfulStartTestCase):
    def expected_files(self) -> set[str]:
        docker_files: set[str] = {
            str(path.relative_to(self.workspace.repository))
            for path in (self.workspace.repository / "docker").rglob("*")
            if path.is_file() and path.name not in {"dev.env", "resolv.conf"}
        }
        return {
            "Dockerfile",
            "docker/modes/dev.env",
            "docker-compose.yml",
            ".dockerignore",
            ".env",
            f"secrets/{SECRET_NAME}",
            *docker_files,
            "migration/products.sql",
            "migration/products_import_guard.sql",
            "scripts/csv_importer.sh",
            "scripts/csv_importer.py",
            "scripts/csv_importer_client.sh",
            "src/index.php",
        }

    def test_only_the_documented_files_exist_inside(self) -> None:
        self.workspace.write_file(".env", "HOST_ONLY=1\n")
        self.workspace.write_file("secrets/other_secret", "other")
        self.workspace.write_file("src/index.txt", "source")
        self.workspace.write_file(".git/config", "git")

        self.succeed()

        self.assertEqual(self.expected_files(), set(self.inner_up().files))
        self.assertNotIn("HOST_ONLY", self.inner_up().files[".env"])

    def test_copied_files_are_identical_and_scripts_stay_executable(self) -> None:
        self.succeed()

        for name in self.expected_files() - {".env", f"secrets/{SECRET_NAME}"}:
            with self.subTest(file=name):
                source: Path = self.workspace.repository / name
                copy: Path = self.project() / name
                self.assertEqual(source.read_bytes(), copy.read_bytes())
                self.assertEqual(
                    source.stat().st_mode & stat.S_IXUSR, copy.stat().st_mode & stat.S_IXUSR
                )

    def test_compose_runs_inside_the_copied_project(self) -> None:
        self.succeed()

        self.assertEqual(str(self.project()), self.inner_up().directory)

    def test_files_of_an_earlier_start_are_replaced(self) -> None:
        self.existing_sandbox()
        (self.project() / "docker").mkdir(parents=True)
        (self.project() / "docker" / "stale").write_text("stale")
        (self.project() / "stale.txt").write_text("stale")

        self.succeed()

        self.assertEqual(self.expected_files(), set(self.inner_up().files))

    def test_failing_copy_exits_1_without_starting(self) -> None:
        (self.workspace.repository / "Dockerfile").unlink()

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*copy the project")
        self.assert_not_started()


class SecretTransferTests(SuccessfulStartTestCase):
    def test_secret_arrives_with_restrictive_modes(self) -> None:
        self.succeed()

        directory: Path = self.project() / "secrets"
        self.assertEqual(self.secret, (directory / SECRET_NAME).read_text())
        self.assertEqual(0o700, stat.S_IMODE(directory.stat().st_mode))
        self.assertEqual(0o600, stat.S_IMODE((directory / SECRET_NAME).stat().st_mode))

    def test_secret_is_taken_from_the_configured_directory(self) -> None:
        directory: Path = self.workspace.root / "my keys $x"
        value: str = self.workspace.write_secret(directory)

        self.succeed(environment={"SECRETS_DIR": str(directory)})

        self.assertEqual(value, self.inner_up().files[f"secrets/{SECRET_NAME}"])

    def test_secret_bytes_are_not_altered(self) -> None:
        value: str = " $x `y` \\n\n\ntrailing  \n"
        self.workspace.write_secret(self.workspace.root / "odd", content=value)

        self.succeed(environment={"SECRETS_DIR": str(self.workspace.root / "odd")})

        self.assertEqual(
            value.encode(), (self.project() / "secrets" / SECRET_NAME).read_bytes()
        )

    def test_secret_replaces_the_read_only_copy_of_an_earlier_start(self) -> None:
        self.succeed()
        self.workspace.forget_calls()
        value: str = self.workspace.write_secret(self.workspace.root / "second")

        self.succeed(environment={"SECRETS_DIR": str(self.workspace.root / "second")})

        self.assertEqual(value, self.inner_up().files[f"secrets/{SECRET_NAME}"])

    def test_secret_never_appears_in_arguments_environment_or_output(self) -> None:
        for runs in ("first", "repeated"):
            with self.subTest(run=runs):
                self.workspace.forget_calls()

                result: subprocess.CompletedProcess[str] = self.succeed()

                self.assertNotIn(self.secret, result.stdout + result.stderr)
                calls: list[Call] = self.workspace.calls()
                self.assertTrue(calls)
                for call in calls:
                    self.assertNotIn(self.secret, " ".join(call.arguments))
                    self.assertNotIn(self.secret, "\n".join(call.environment.values()))

    def test_failing_secret_transfer_exits_1_without_revealing_it(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": f"secrets/{SECRET_NAME}"}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*root credential")
        self.assertNotIn(self.secret, result.stdout + result.stderr)
        self.assert_not_started()

    def test_absent_secret_file_allows_default_local_start(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={"SECRETS_DIR": "nowhere"}
        )

        self.assert_status(result, 0)
        self.assertNotIn(f"secrets/{SECRET_NAME}", self.inner_up().files)


class SettingsFileTests(SuccessfulStartTestCase):
    def settings(self) -> list[str]:
        return self.inner_up().files[".env"].splitlines()




    def test_failing_settings_write_exits_1_without_starting(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": "htzshop/.env"}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*settings")
        self.assert_not_started()


class InnerComposeTests(SuccessfulStartTestCase):
    def test_start_outside_dev_uses_only_the_written_settings(self) -> None:
        self.succeed()

        self.assertEqual(UP, self.inner_up().arguments)

    def test_dev_start_writes_keyword_mode_to_guest_dotenv(self) -> None:
        self.succeed("--dev")

        self.assertEqual(UP, self.inner_up().arguments)
        self.assertIn('LLM_PROVIDER="keyword"', self.inner_up().files[".env"])

    def test_further_arguments_arrive_unaltered(self) -> None:
        self.succeed("--dev", *HOSTILE_ARGUMENTS)

        self.assertEqual([*UP, *HOSTILE_ARGUMENTS], self.inner_up().arguments)
        self.assertEqual([], list(self.workspace.root.rglob("pwned")))

    def test_dev_flag_after_another_argument_is_only_passed_on(self) -> None:
        self.succeed("--no-color", "--dev")

        self.assertEqual([*UP, "--no-color", "--dev"], self.inner_up().arguments)

    def test_failing_up_exits_1_publishes_nothing_and_keeps_the_sandbox(self) -> None:
        self.workspace.configure(inner={"up_status": 17})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, rf"(?m)^error: .*{NAME}.*kept")
        self.assertEqual([], self.port_commands())
        self.assertNotIn("web: published", result.stdout)
        self.assertNotIn("rm", self.sbx_verbs())
        self.assertNotIn("stop", self.sbx_verbs())
        self.assertTrue(self.project().is_dir())

    def test_first_start_takes_nothing_down(self) -> None:
        self.succeed()

        self.assertEqual([], self.inner_calls("down"))

    def test_earlier_stack_is_taken_down_before_replacement(self) -> None:
        self.succeed()
        (self.project() / "marker-of-earlier-start").write_text("old")
        self.workspace.forget_calls()

        self.succeed()

        down: list[Call] = self.inner_calls("down")
        self.assertEqual([DOWN], [call.arguments for call in down])
        self.assertEqual(str(self.project()), down[0].directory)
        self.assertIn("marker-of-earlier-start", down[0].files)
        self.assertNotIn("marker-of-earlier-start", self.inner_up().files)

    def test_earlier_stack_without_settings_file_is_taken_down(self) -> None:
        self.existing_sandbox()
        self.project().mkdir()
        (self.project() / "docker-compose.yml").write_text("services: {}\n")

        self.succeed()

        self.assertEqual(
            [["compose", "down", "--remove-orphans"]],
            [call.arguments for call in self.inner_calls("down")],
        )

    def test_failing_down_exits_1_and_keeps_the_earlier_files(self) -> None:
        self.succeed()
        (self.project() / "marker-of-earlier-start").write_text("old")
        self.workspace.forget_calls()
        self.workspace.configure(inner={"down_status": 1})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*down")
        self.assertTrue((self.project() / "marker-of-earlier-start").is_file())
        self.assertEqual([], self.inner_calls("up"))
        self.assertEqual([], self.port_commands())

    def test_resume_creates_nothing_and_publishes_once(self) -> None:
        self.succeed()
        self.workspace.forget_calls()

        self.succeed()

        self.assertNotIn("create", self.sbx_verbs())
        self.assertEqual([[NAME, DEFAULT_SPECIFICATION]], self.published())


class RenderedSandboxStackTests(SuccessfulStartTestCase):
    def setUp(self) -> None:
        require_compose()
        super().setUp()

    def rendered(self, *arguments: str, environment: dict[str, str]) -> dict[str, Any]:
        self.succeed(*arguments, environment=environment)
        call: Call = self.inner_up()
        position: int = call.arguments.index("up")
        result: subprocess.CompletedProcess[str] = self.workspace.render(
            call.arguments[1:position], directory=self.project()
        )
        self.assert_status(result, 0)
        configuration: dict[str, Any] = json.loads(result.stdout)
        return configuration

    def test_copied_project_renders_with_standard_runtime_and_only_web_published(self) -> None:
        for arguments, environment in (
            (("--dev",), {"WEB_PORT": "18241"}),
            ((), {"WEB_PORT": "18241", "LLM_PROVIDER": "keyword"}),
        ):
            with self.subTest(arguments=arguments):
                self.workspace.forget_calls()

                configuration: dict[str, Any] = self.rendered(
                    *arguments, environment=environment
                )

                services: dict[str, Any] = configuration["services"]
                self.assertTrue(all("runtime" not in item for item in services.values()))
                published: list[str] = [
                    name for name, item in services.items() if item.get("ports")
                ]
                self.assertEqual(["web"], published)
                port: dict[str, Any] = services["web"]["ports"][0]
                self.assertEqual(
                    ("0.0.0.0", "18241", 8080),
                    (port["host_ip"], port["published"], port["target"]),
                )


class PublishTests(SuccessfulStartTestCase):
    def record(self) -> str:
        return (self.home() / RECORD).read_text()

    def test_default_publishes_web_on_loopback_only(self) -> None:
        self.succeed()

        self.assertEqual([[NAME, DEFAULT_SPECIFICATION]], self.published())
        self.assertEqual(
            [
                ["unpublish", NAME, DEFAULT_SPECIFICATION],
                ["publish", NAME, DEFAULT_SPECIFICATION],
            ],
            self.port_commands(),
        )
        self.assertEqual(f"{DEFAULT_SPECIFICATION}\n", self.record())

    def test_configured_address_and_port_form_the_specification(self) -> None:
        self.succeed(
            environment={"WEB_BIND_ADDRESS": "192.0.2.7", "WEB_PORT": "18241"}
        )

        self.assertEqual([[NAME, "192.0.2.7:18241:18241/tcp4"]], self.published())

    def test_changed_specification_replaces_the_recorded_one(self) -> None:
        self.succeed(environment={"WEB_BIND_ADDRESS": "0.0.0.0", "WEB_PORT": "18241"})
        self.workspace.forget_calls()

        self.succeed()

        self.assertEqual([[NAME, DEFAULT_SPECIFICATION]], self.published())
        self.assertEqual(
            ["unpublish", NAME, "0.0.0.0:18241:18241/tcp4"], self.port_commands()[0]
        )
        self.assertEqual(f"{DEFAULT_SPECIFICATION}\n", self.record())

    def test_failing_removal_of_the_old_specification_warns_and_continues(self) -> None:
        self.existing_sandbox()
        (self.home() / RECORD).write_text("127.0.0.1:9:9/tcp4\n")

        result: subprocess.CompletedProcess[str] = self.succeed()

        self.assertIn("127.0.0.1:9:9/tcp4", result.stderr)
        self.assertEqual([[NAME, DEFAULT_SPECIFICATION]], self.published())

    def test_failing_publish_exits_1_and_records_nothing(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": "port publish"}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*publish")
        self.assertFalse((self.home() / RECORD).exists())
        self.assertNotIn("web: published", result.stdout)

    def test_failing_record_exits_1(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": 'printf "%s\\n" "$1"'}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*record")


class OutputTests(SuccessfulStartTestCase):
    def test_default_output_names_sandbox_and_loopback_address(self) -> None:
        result: subprocess.CompletedProcess[str] = self.succeed("--dev")

        self.assertEqual(
            [f"sandbox: docker sandbox {NAME}", "web: published on 127.0.0.1:8080"],
            result.stdout.splitlines(),
        )

    def test_configured_name_and_address_are_printed(self) -> None:
        result: subprocess.CompletedProcess[str] = self.succeed(
            "--dev",
            environment={
                "SANDBOX_NAME": "htzt-unit",
                "WEB_BIND_ADDRESS": "192.0.2.7",
                "WEB_PORT": "18241",
            },
        )

        self.assertEqual(
            [
                "sandbox: docker sandbox htzt-unit",
                "web: published on 192.0.2.7:18241",
            ],
            result.stdout.splitlines(),
        )





if __name__ == "__main__":
    unittest.main()


class SandboxInputTests(SuccessfulStartTestCase):
    def test_local_catalog_is_excluded_from_automatic_guest_transfer(self) -> None:
        self.workspace.write_file("migration/catalog_no_prices.csv", "id,name\n1,שלום\n")
        self.workspace.write_file("my-catalog/data.csv", "id,name\n2,בדיקה\n")
        self.succeed(environment={"CATALOG_DIR": "./my-catalog", "CATALOG_FILENAME": "data.csv"})
        files = self.inner_up().files
        self.assertFalse({name for name in files if name.endswith(".csv")})
        self.assertNotIn("CATALOG_", files[".env"])

    def test_fallback_reads_dotenv_and_transfers_provider_secret_only_over_stdin(self) -> None:
        key = "local-test-provider-sentinel"
        self.workspace.write_file(
            ".env",
            f"WEB_PORT=18241\nSANDBOX_NAME=htzt-unit\nANTHROPIC_API_KEY={key}\nANTHROPIC_MODEL=test-model\n",
        )
        result = self.workspace.script("start.sh", "--sandbox")
        self.assert_status(result, 0)
        self.assertEqual([["htzt-unit", "127.0.0.1:18241:18241/tcp4"]], self.published())
        dotenv = self.home("htzt-unit") / "htzshop/.env"
        self.assertEqual(0o600, stat.S_IMODE(dotenv.stat().st_mode))
        self.assertIn(f'ANTHROPIC_API_KEY="{key}"', dotenv.read_text())
        self.assertNotIn(key, result.stdout + result.stderr)
        for call in self.workspace.calls():
            self.assertNotIn(key, " ".join(call.arguments))
        self.assertEqual([], self.workspace.engine_calls("up"))

    def test_dev_sandbox_omits_configured_provider_credentials(self) -> None:
        self.workspace.write_file(".env", "ANTHROPIC_API_KEY=local-test-key\nANTHROPIC_MODEL=test-model\n")
        self.succeed("--dev")
        dotenv = self.inner_up().files[".env"]
        self.assertIn('LLM_PROVIDER="keyword"', dotenv)
        self.assertNotIn("local-test-key", dotenv)
