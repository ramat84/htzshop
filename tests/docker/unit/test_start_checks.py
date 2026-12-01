from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import SECRET_NAME, Call
from unit.start_case import (
    DEV_ARGUMENTS,
    DOTENV_ARGUMENTS,
    LINE_FALLBACK,
    LINE_GVISOR,
    LINE_NONE,
    REQUIRED,
    StartTestCase,
)

INVALID_RUNTIMES: Final[tuple[str, ...]] = (
    "absent",
    "RUNSC",
    "Runc",
    "runc ",
    " runsc",
    "runsc-nightly",
    "kata",
    "io.containerd.runc.v2",
    "runsc|runc",
    "*",
    "runsc;touch pwned",
    "$(touch pwned)",
    "רונrunsc",
    "r" * 20000,
)


class PreflightTests(StartTestCase):
    def test_failing_compose_version_exits_3_naming_the_requirement(self) -> None:
        self.workspace.configure(docker={"version_status": 1})

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 3)
        self.assertRegex(result.stderr, r"(?m)^error: .*Docker.*Compose")
        self.assertEqual(
            [["compose", "version"]],
            [call.arguments for call in self.workspace.calls("docker")],
        )
        self.assert_nothing_started()

    def test_missing_docker_cli_exits_3(self) -> None:
        (self.workspace.shims / "docker").unlink()

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 3)
        self.assertRegex(result.stderr, r"(?m)^error: .*Docker")
        self.assert_nothing_started()

    def test_compose_check_precedes_setting_checks(self) -> None:
        self.workspace.configure(docker={"version_status": 1})

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"CONTAINER_RUNTIME": "absent"}
        )

        self.assert_status(result, 3)
        self.assertNotIn("CONTAINER_RUNTIME", result.stderr)

    def test_unreadable_dotenv_syntax_exits_2(self) -> None:
        self.workspace.write_file(".env", 'AWS_REGION="unterminated\n')

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 2)
        self.assertRegex(result.stderr, r"(?m)^error: .*settings")
        self.assert_nothing_started()


class RuntimeSettingTests(StartTestCase):
    def test_invalid_runtime_in_environment_exits_2_naming_it(self) -> None:
        self.engine("runsc", "runc")
        for value in INVALID_RUNTIMES:
            with self.subTest(value=value[:40]):
                self.workspace.forget_calls()

                result: subprocess.CompletedProcess[str] = self.start(
                    "--dev", environment={"CONTAINER_RUNTIME": value}
                )

                self.assert_rejected(result, "CONTAINER_RUNTIME")
                self.assertFalse((self.workspace.repository / "pwned").exists())

    def test_invalid_runtime_in_dotenv_exits_2_naming_it(self) -> None:
        self.engine("runsc", "runc")
        for line in ("CONTAINER_RUNTIME=kata", 'CONTAINER_RUNTIME="runc "'):
            with self.subTest(line=line):
                self.workspace.forget_calls()
                self.workspace.write_file(".env", f"{line}\n")

                result: subprocess.CompletedProcess[str] = self.start("--dev")

                self.assert_rejected(result, "CONTAINER_RUNTIME")

    def test_every_documented_runtime_value_is_accepted(self) -> None:
        self.engine("runsc")
        for value in ("", "runsc", "runc"):
            with self.subTest(value=value):
                result: subprocess.CompletedProcess[str] = self.start(
                    "--dev", environment={"CONTAINER_RUNTIME": value}
                )

                self.assert_status(result, 0)


class SecretTests(StartTestCase):
    def secret_file(self) -> Path:
        return self.workspace.repository / "secrets" / SECRET_NAME

    def assert_secret_rejected(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assert_rejected(result, SECRET_NAME, "scripts/create-secrets.sh")

    def test_missing_secret_exits_2_naming_secret_and_script(self) -> None:
        shutil.rmtree(self.workspace.repository / "secrets")
        for arguments, environment in ((("--dev",), {}), ((), REQUIRED)):
            with self.subTest(arguments=arguments):
                result: subprocess.CompletedProcess[str] = self.start(
                    *arguments, environment=environment
                )

                self.assert_secret_rejected(result)

    def test_empty_secret_exits_2(self) -> None:
        self.workspace.write_secret(self.workspace.repository / "empty", content="")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": "empty"}
        )

        self.assert_secret_rejected(result)

    def test_directory_in_place_of_secret_exits_2(self) -> None:
        (self.workspace.repository / "odd" / SECRET_NAME).mkdir(parents=True)

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": "odd"}
        )

        self.assert_secret_rejected(result)

    def test_dangling_secret_symlink_exits_2(self) -> None:
        (self.workspace.repository / "linked").mkdir()
        (self.workspace.repository / "linked" / SECRET_NAME).symlink_to("nowhere")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": "linked"}
        )

        self.assert_secret_rejected(result)

    @unittest.skipIf(os.geteuid() == 0, "root can read a file of mode 000")
    def test_unreadable_secret_exits_2(self) -> None:
        self.secret_file().chmod(0o000)

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_secret_rejected(result)

    def test_missing_secret_message_names_the_configured_path(self) -> None:
        directory: Path = self.workspace.root / "absent keys"

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": str(directory)}
        )

        self.assert_rejected(result, str(directory / SECRET_NAME))

    def test_absolute_secrets_dir_with_spaces_is_accepted(self) -> None:
        directory: Path = self.workspace.root / "my keys $x"
        self.workspace.write_secret(directory)
        shutil.rmtree(self.workspace.repository / "secrets")
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": str(directory)}
        )

        self.assert_status(result, 0)

    def test_secrets_dir_from_dotenv_is_honoured(self) -> None:
        self.workspace.write_secret(self.workspace.repository / "from-dotenv")
        shutil.rmtree(self.workspace.repository / "secrets")
        self.workspace.write_file(".env", "SECRETS_DIR=./from-dotenv\n")
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)

    def test_empty_secrets_dir_falls_back_to_default(self) -> None:
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": ""}
        )

        self.assert_status(result, 0)

    def test_secret_created_by_the_documented_step_is_accepted(self) -> None:
        shutil.rmtree(self.workspace.repository / "secrets")
        self.assert_status(self.workspace.script("create-secrets.sh"), 0)
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)

    def test_secret_never_appears_in_output_arguments_or_environment(self) -> None:
        for runtimes in (("runsc",), ("runc",)):
            with self.subTest(runtimes=runtimes):
                self.workspace.forget_calls()
                self.engine(*runtimes)

                result: subprocess.CompletedProcess[str] = self.start("--dev")

                self.assert_status(result, 0)
                self.assertNotIn(self.secret, result.stdout + result.stderr)
                calls: list[Call] = self.workspace.calls()
                self.assertTrue(calls, "expected recorded calls")
                for call in calls:
                    self.assertNotIn(self.secret, " ".join(call.arguments))
                    self.assertNotIn(self.secret, "\n".join(call.environment.values()))


class RequiredSettingTests(StartTestCase):
    def test_missing_or_empty_setting_outside_dev_exits_2_naming_it(self) -> None:
        self.engine("runsc")
        for name in REQUIRED:
            others: dict[str, str] = {k: v for k, v in REQUIRED.items() if k != name}
            for label, environment in (("unset", others), ("empty", {**others, name: ""})):
                with self.subTest(name=name, state=label):
                    self.workspace.forget_calls()

                    result: subprocess.CompletedProcess[str] = self.start(
                        environment=environment
                    )

                    self.assert_rejected(result, name)

    def test_required_settings_are_checked_with_explicit_runc(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={"CONTAINER_RUNTIME": "runc"}
        )

        self.assert_rejected(result, "AWS_REGION")

    def test_required_settings_are_checked_before_the_sandbox_path(self) -> None:
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"AWS_REGION": "eu-west-1"}
        )

        self.assert_rejected(result, "BEDROCK_MODEL_ID")

    def test_empty_environment_value_overrides_dotenv_value(self) -> None:
        self.workspace.write_file(
            ".env", "AWS_REGION=eu-west-1\nBEDROCK_MODEL_ID=model\n"
        )

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"BEDROCK_MODEL_ID": ""}
        )

        self.assert_rejected(result, "BEDROCK_MODEL_ID")

    def test_commented_example_as_dotenv_still_requires_region(self) -> None:
        shutil.copy2(
            self.workspace.repository / ".env.example", self.workspace.repository / ".env"
        )

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_rejected(result, "AWS_REGION")

    def test_dev_needs_no_region_or_model(self) -> None:
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)

    def test_settings_from_dotenv_satisfy_the_check(self) -> None:
        self.workspace.write_file(
            ".env", "AWS_REGION=\"eu-west-1\"\nBEDROCK_MODEL_ID='m=1'\n"
        )

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"CONTAINER_RUNTIME": "runc"}
        )

        self.assert_status(result, 0)


class CheckOrderTests(StartTestCase):
    def test_runtime_is_reported_before_secret_and_settings(self) -> None:
        shutil.rmtree(self.workspace.repository / "secrets")

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"CONTAINER_RUNTIME": "absent"}
        )

        self.assert_rejected(result, "CONTAINER_RUNTIME")
        self.assertNotIn(SECRET_NAME, result.stderr)
        self.assertNotIn("AWS_REGION", result.stderr)

    def test_secret_is_reported_before_settings(self) -> None:
        shutil.rmtree(self.workspace.repository / "secrets")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_rejected(result, SECRET_NAME)
        self.assertNotIn("AWS_REGION", result.stderr)

    def test_region_is_reported_before_model(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_rejected(result, "AWS_REGION")
        self.assertNotIn("BEDROCK_MODEL_ID", result.stderr)

    def test_failed_check_never_queries_the_engine(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 2)
        self.assertEqual(
            [], self.workspace.engine_calls("info"), "expected checks before selection"
        )


class PrecedenceTests(StartTestCase):
    FILE_VALUES: Final[dict[str, str]] = {
        "WEB_PORT": "18242",
        "WEB_BIND_ADDRESS": "127.0.0.2",
        "SUBNET_PREFIX": "10.242",
        "AWS_REGION": "file-region",
        "BEDROCK_MODEL_ID": "file-model",
        "SANDBOX_NAME": "file-sandbox",
        "SANDBOX_TEMPLATE": "file-template",
    }
    SHELL_VALUES: Final[dict[str, str]] = {
        "WEB_PORT": "18241",
        "WEB_BIND_ADDRESS": "127.0.0.3",
        "SUBNET_PREFIX": "10.241",
        "AWS_REGION": "shell-region",
        "BEDROCK_MODEL_ID": "shell-model",
        "SANDBOX_NAME": "shell-sandbox",
        "SANDBOX_TEMPLATE": "shell-template",
    }

    def forwarded(
        self, *arguments: str, environment: dict[str, str] | None = None
    ) -> dict[str, str]:
        self.engine("runc")
        self.workspace.write_file(
            ".env", "".join(f"{name}={value}\n" for name, value in self.FILE_VALUES.items())
        )
        result: subprocess.CompletedProcess[str] = self.start(
            *arguments, environment=environment
        )
        self.assert_status(result, 0)
        return self.sandbox_call().environment

    def test_dotenv_values_reach_the_sandbox_script(self) -> None:
        environment: dict[str, str] = self.forwarded()

        for name, value in self.FILE_VALUES.items():
            with self.subTest(name=name):
                self.assertEqual(value, environment.get(name))

    def test_environment_values_win_over_dotenv(self) -> None:
        environment: dict[str, str] = self.forwarded(
            "--dev", environment=self.SHELL_VALUES
        )

        for name, value in self.SHELL_VALUES.items():
            with self.subTest(name=name):
                self.assertEqual(value, environment.get(name))

    def test_secrets_dir_from_environment_wins_over_dotenv(self) -> None:
        self.workspace.write_secret(self.workspace.repository / "shell-keys")
        self.workspace.write_file(".env", "SECRETS_DIR=./missing\n")
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": "shell-keys"}
        )

        self.assert_status(result, 0)
        self.assertEqual(
            str(self.workspace.repository / "shell-keys"),
            self.sandbox_call().environment.get("SECRETS_DIR"),
        )

    def test_dotenv_quotes_comments_and_interpolation_are_resolved(self) -> None:
        self.workspace.write_file(
            ".env",
            'AWS_REGION="eu-west-1" # chosen\n'
            "BASE=nova\n"
            "BEDROCK_MODEL_ID=amazon.${BASE}-lite-v1:0\n",
        )
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        environment: dict[str, str] = self.sandbox_call().environment

        self.assertEqual("eu-west-1", environment.get("AWS_REGION"))
        self.assertEqual("amazon.nova-lite-v1:0", environment.get("BEDROCK_MODEL_ID"))

    def test_environment_runtime_runsc_wins_over_dotenv_runc(self) -> None:
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=runc\n")
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runsc"}
        )

        self.assert_status(result, 0)
        self.assertIn(LINE_GVISOR, result.stdout.splitlines())
        self.assertEqual("runsc", self.only_call("up").environment["CONTAINER_RUNTIME"])

    def test_environment_runtime_runc_wins_over_dotenv_runsc(self) -> None:
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=runsc\n")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runc"}
        )

        self.assert_status(result, 0)
        self.assertIn(LINE_NONE, result.stdout.splitlines())
        self.assertEqual("runc", self.only_call("up").environment["CONTAINER_RUNTIME"])


class MultilineValueTests(StartTestCase):
    BLOB: Final[str] = "saved settings\nCONTAINER_RUNTIME=runc"

    def assert_not_unsandboxed(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertNotIn(
            LINE_NONE,
            result.stdout.splitlines(),
            "CONTAINER_RUNTIME was never set to runc, but an unrelated multi-line value "
            "made start.sh run unsandboxed",
        )
        for call in self.workspace.engine_calls("up"):
            self.assertNotEqual("runc", call.environment.get("CONTAINER_RUNTIME"))

    def test_unrelated_environment_value_cannot_switch_off_the_sandbox(self) -> None:
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"APP_NOTES": self.BLOB}
        )

        self.assert_status(result, 0)
        self.assert_not_unsandboxed(result)
        self.assertIn(LINE_GVISOR, result.stdout.splitlines())

    def test_unrelated_dotenv_value_cannot_switch_off_the_sandbox(self) -> None:
        self.engine("runc")
        self.workspace.write_file(".env", f'APP_NOTES="{self.BLOB}"\n')

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)
        self.assert_not_unsandboxed(result)
        self.assertIn(LINE_FALLBACK, result.stdout.splitlines())

    def test_unrelated_value_cannot_satisfy_a_missing_required_setting(self) -> None:
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            environment={
                "APP_NOTES": "x\nAWS_REGION=eu-west-1",
                "BEDROCK_MODEL_ID": "model",
                "CONTAINER_RUNTIME": "runc",
            }
        )

        self.assert_rejected(result, "AWS_REGION")

    def test_multiline_runtime_value_is_invalid(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runc\nabsent"}
        )

        self.assert_rejected(result, "CONTAINER_RUNTIME")


class SettingsReadTests(StartTestCase):
    def test_settings_are_read_without_contacting_the_engine(self) -> None:
        for dotenv in (False, True):
            with self.subTest(dotenv=dotenv):
                self.workspace.forget_calls()
                if dotenv:
                    self.workspace.write_file(".env", "WEB_PORT=1\n")

                result: subprocess.CompletedProcess[str] = self.start()

                self.assert_status(result, 2)
                reads: list[Call] = self.workspace.engine_calls("config")
                expected: list[str] = [
                    "compose",
                    *(DOTENV_ARGUMENTS if dotenv else []),
                    *DEV_ARGUMENTS,
                    "config",
                    "--format",
                    "json",
                ]
                self.assertEqual([expected], [call.arguments for call in reads])
                self.assertEqual(
                    [["compose", "version"], expected],
                    [call.arguments for call in self.workspace.calls("docker")],
                )
                self.assertEqual("dev", reads[0].environment["COMPOSE_PROFILES"])


if __name__ == "__main__":
    unittest.main()
