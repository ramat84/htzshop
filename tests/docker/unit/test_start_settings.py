from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import Call
from unit.start_case import LINE_GVISOR, LINE_NONE, REQUIRED, StartTestCase

SETTINGS: Final[tuple[str, ...]] = (
    "CONTAINER_RUNTIME",
    "AWS_REGION",
    "BEDROCK_MODEL_ID",
    "SECRETS_DIR",
    "LLM_API_RESOLV_CONF",
)
KEYS: Final[tuple[str, ...]] = (
    "container_runtime",
    "web_bind_address",
    "web_port",
    "subnet_prefix",
    "secrets_dir",
    "aws_region",
    "bedrock_model_id",
    "llm_api_resolv_conf",
    "sandbox_name",
    "sandbox_template",
)
HOSTILE: Final[dict[str, str]] = {
    "newline": "a\nb",
    "tab": "a\tb",
    "carriage return": "a\rb",
    "escape": "a\x1bb",
    "delete": "a\x7fb",
    "next line": "a\u0085b",
    "quote": 'a"b',
    "backslash": "a\\b",
    "less than": "a<b",
    "greater than": "a>b",
    "ampersand": "a&b",
}
DOTENV_FORMS: Final[dict[str, str]] = {
    "multi-line quoted": '"a\nb"',
    "escaped newline": '"a\\nb"',
    "escaped tab": '"a\\tb"',
    "single-quoted quote": "'a\"b'",
    "single-quoted backslash": "'a\\b'",
}
NOTES_KEY: Final[str] = "A_NOTES"
LAYOUT_MUTATIONS: Final[tuple[str, ...]] = (
    "other_block",
    "unknown_key",
    "secret_key",
    "compact",
    "indent4",
    "no_secret_file",
    "no_resolver_target",
    "resolver_twice",
    "empty",
    "truncated",
    "conflicting_key:container_runtime",
)


class SettingsCase(StartTestCase):
    def assert_only_resolution_ran(self) -> None:
        calls: list[Call] = self.workspace.calls("docker")
        self.assertEqual(["version", "config"], [call.subcommand for call in calls][:2])
        self.assertEqual(2, len(calls), [call.arguments for call in calls])
        self.assertEqual([], self.workspace.calls("sandbox-stub"))

    def assert_invalid(self, result: subprocess.CompletedProcess[str], name: str) -> None:
        self.assert_status(result, 2)
        self.assertIn(f"error: invalid value for setting {name}", result.stderr.splitlines())
        self.assert_only_resolution_ran()
        self.assertNotIn(self.secret, result.stdout + result.stderr)

    def started(self, *arguments: str, environment: dict[str, str] | None = None) -> Call:
        result: subprocess.CompletedProcess[str] = self.start(
            *arguments, environment=environment
        )
        self.assert_status(result, 0)
        return self.sandbox_call()


class UnrelatedValueTests(SettingsCase):
    BLOBS: Final[dict[str, str]] = {
        "CONTAINER_RUNTIME": "x\nCONTAINER_RUNTIME=runc\ny",
        "AWS_REGION": "x\nAWS_REGION=x",
        "BEDROCK_MODEL_ID": "x\nBEDROCK_MODEL_ID=x",
    }

    def sources(self, blob: str) -> dict[str, tuple[dict[str, str], str]]:
        return {
            "shell": ({NOTES_KEY: blob}, ""),
            "multi-line quoted": ({}, f'{NOTES_KEY}="{blob}"\n'),
            "escaped": ({}, f'{NOTES_KEY}="{blob.replace(chr(10), chr(92) + "n")}"\n'),
            "single-quoted": ({}, f"{NOTES_KEY}='{blob}'\n"),
        }

    def test_forged_runtime_line_never_changes_the_runtime(self) -> None:
        self.engine("runsc")
        for label, (environment, dotenv) in self.sources(self.BLOBS["CONTAINER_RUNTIME"]).items():
            with self.subTest(source=label):
                self.workspace.forget_calls()
                self.workspace.write_file(".env", dotenv)

                result: subprocess.CompletedProcess[str] = self.start(
                    "--dev", environment=environment
                )

                self.assert_status(result, 0)
                self.assertIn(LINE_GVISOR, result.stdout.splitlines())
                self.assertNotIn(LINE_NONE, result.stdout.splitlines())
                self.assertEqual("runsc", self.only_call("up").environment["CONTAINER_RUNTIME"])

    def test_forged_required_setting_line_never_satisfies_the_check(self) -> None:
        self.engine("runsc")
        for name in ("AWS_REGION", "BEDROCK_MODEL_ID"):
            others: dict[str, str] = {k: v for k, v in REQUIRED.items() if k != name}
            for label, (environment, dotenv) in self.sources(self.BLOBS[name]).items():
                with self.subTest(setting=name, source=label):
                    self.workspace.forget_calls()
                    self.workspace.write_file(".env", dotenv)

                    result: subprocess.CompletedProcess[str] = self.start(
                        environment={**others, **environment}
                    )

                    self.assert_rejected(result, name)

    def test_forged_line_inside_a_setting_value_is_refused_not_obeyed(self) -> None:
        forged: str = 'x",\n    "container_runtime": "runc'
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"AWS_REGION": forged}
        )

        self.assert_invalid(result, "AWS_REGION")
        self.assertNotIn(LINE_NONE, result.stdout)


class HostileValueTests(SettingsCase):
    def test_hostile_value_in_the_shell_is_refused_naming_the_setting(self) -> None:
        self.engine("runsc")
        for name in SETTINGS:
            for label, value in HOSTILE.items():
                with self.subTest(setting=name, value=label):
                    self.workspace.forget_calls()

                    result: subprocess.CompletedProcess[str] = self.start(
                        "--dev", environment={name: value}
                    )

                    self.assert_invalid(result, name)

    def test_hostile_value_in_dotenv_is_refused_naming_the_setting(self) -> None:
        self.engine("runsc")
        for name in SETTINGS:
            for label, text in DOTENV_FORMS.items():
                with self.subTest(setting=name, form=label):
                    self.workspace.forget_calls()
                    self.workspace.write_file(".env", f"{name}={text}\n")

                    result: subprocess.CompletedProcess[str] = self.start("--dev")

                    self.assert_invalid(result, name)

    def test_other_forwarded_values_are_refused_too(self) -> None:
        for name in ("SANDBOX_NAME", "SANDBOX_TEMPLATE"):
            for label in ("newline", "quote", "backslash", "next line"):
                with self.subTest(setting=name, value=label):
                    self.workspace.forget_calls()

                    result: subprocess.CompletedProcess[str] = self.start(
                        "--dev", environment={name: HOSTILE[label]}
                    )

                    self.assert_invalid(result, name)

    def test_value_check_comes_before_every_other_check(self) -> None:
        shutil.rmtree(self.workspace.repository / "secrets")

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"BEDROCK_MODEL_ID": 'a"b', "CONTAINER_RUNTIME": "absent"}
        )

        self.assert_invalid(result, "BEDROCK_MODEL_ID")

    def test_plain_values_with_spaces_and_unicode_are_accepted(self) -> None:
        value: str = "eu west \u05e9\u05dc\u05d5\u05dd"
        self.engine("runc")

        call: Call = self.started("--dev", environment={"AWS_REGION": value})

        self.assertEqual(value, call.environment["AWS_REGION"])


class LayoutTests(SettingsCase):
    def assert_unreadable(self, mutation: str) -> None:
        self.workspace.forget_calls()
        self.workspace.configure(docker={"config_mutation": mutation})

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 2)
        self.assertIn("error: cannot read settings", result.stderr.splitlines())
        self.assert_only_resolution_ran()

    def test_missing_or_repeated_key_is_refused(self) -> None:
        for key in KEYS:
            for kind in ("missing_key", "duplicate_key"):
                with self.subTest(key=key, kind=kind):
                    self.assert_unreadable(f"{kind}:{key}")

    def test_altered_layout_is_refused(self) -> None:
        for mutation in LAYOUT_MUTATIONS:
            with self.subTest(mutation=mutation):
                self.assert_unreadable(mutation)

    def test_unaltered_layout_is_accepted(self) -> None:
        self.engine("runsc")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)


class ResolutionFailureTests(SettingsCase):
    def test_failing_compose_exits_2_with_its_message_and_ours(self) -> None:
        self.workspace.configure(
            docker={"config_failure": "boom from compose", "config_status": 1}
        )

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 2)
        self.assertIn("boom from compose", result.stderr)
        self.assertIn("error: cannot resolve settings", result.stderr.splitlines())
        self.assert_only_resolution_ran()

    def test_settings_compose_cannot_parse_exit_2(self) -> None:
        for dotenv in ('AWS_REGION="open\n', "WEB_BIND_ADDRESS=not-an-address\n"):
            with self.subTest(dotenv=dotenv):
                self.workspace.forget_calls()
                self.workspace.write_file(".env", dotenv)

                result: subprocess.CompletedProcess[str] = self.start("--dev")

                self.assert_status(result, 2)
                self.assertIn("error: cannot resolve settings", result.stderr.splitlines())
                self.assert_only_resolution_ran()


class ComposeRulesTests(SettingsCase):
    def test_quoted_export_and_interpolated_values_are_what_compose_uses(self) -> None:
        self.engine("runc")
        self.workspace.write_file(
            ".env",
            "export AWS_REGION=eu-west-1\n"
            "BEDROCK_MODEL_ID='a # b'\n"
            'SANDBOX_NAME="${NAME_SOURCE:-fallback}"\n'
            "SANDBOX_TEMPLATE=${NAME_SOURCE:-t}-template\n"
            'SUBNET_PREFIX="10.99" # comment\n',
        )

        call: Call = self.started()

        self.assertEqual(
            ["eu-west-1", "a # b", "fallback", "t-template", "10.99"],
            [
                call.environment[name]
                for name in (
                    "AWS_REGION",
                    "BEDROCK_MODEL_ID",
                    "SANDBOX_NAME",
                    "SANDBOX_TEMPLATE",
                    "SUBNET_PREFIX",
                )
            ],
        )

    def test_shell_wins_over_dotenv_for_interpolation_sources(self) -> None:
        self.engine("runc")
        self.workspace.write_file(".env", 'SANDBOX_NAME="${NAME_SOURCE:-fallback}"\n')

        call: Call = self.started("--dev", environment={"NAME_SOURCE": "from-shell"})

        self.assertEqual("from-shell", call.environment["SANDBOX_NAME"])


class DollarTests(SettingsCase):
    def test_dollar_signs_are_used_undoubled_for_the_resolver_file(self) -> None:
        self.engine("runsc")
        directory: Path = self.workspace.repository
        cases: dict[str, tuple[str, dict[str, str], str]] = {
            "single dollar": ("r$olv", {"LLM_API_RESOLV_CONF": str(directory / "r$olv")}, ""),
            "two dollars": ("r$$olv", {"LLM_API_RESOLV_CONF": str(directory / "r$$olv")}, ""),
            "dotenv escape": ("e$olv", {}, "LLM_API_RESOLV_CONF=./e$$olv\n"),
        }
        for label, (name, environment, dotenv) in cases.items():
            with self.subTest(case=label):
                self.workspace.forget_calls()
                self.workspace.write_file(name, "nameserver 192.0.2.53\n")
                self.workspace.write_file(".env", dotenv)

                result: subprocess.CompletedProcess[str] = self.start(
                    environment={**REQUIRED, **environment}
                )

                self.assert_status(result, 0)
                self.assertIn(LINE_GVISOR, result.stdout.splitlines())

    def test_dollar_signs_reach_the_sandbox_script_undoubled(self) -> None:
        self.engine("runc")
        self.workspace.write_secret(self.workspace.repository / "k$d")
        for value in ("a$b", "a$$b", "$", "$$$"):
            with self.subTest(value=value):
                self.workspace.forget_calls()

                call: Call = self.started(
                    "--dev", environment={"AWS_REGION": value, "SECRETS_DIR": "k$d"}
                )

                self.assertEqual(value, call.environment["AWS_REGION"])
                self.assertEqual(
                    str(self.workspace.repository / "k$d"), call.environment["SECRETS_DIR"]
                )


class TildeTests(SettingsCase):
    def setUp(self) -> None:
        super().setUp()
        self.engine("runc")
        self.workspace.write_secret(self.workspace.home / "s")

    def test_tilde_secrets_dir_is_checked_and_forwarded_expanded(self) -> None:
        for label, environment, dotenv in (
            ("shell", {"SECRETS_DIR": "~/s"}, ""),
            ("dotenv", {}, "SECRETS_DIR=~/s\n"),
        ):
            with self.subTest(source=label):
                self.workspace.forget_calls()
                self.workspace.write_file(".env", dotenv)

                call: Call = self.started("--dev", environment=environment)

                self.assertEqual(str(self.workspace.home / "s"), call.environment["SECRETS_DIR"])

    def test_missing_tilde_secret_names_the_expanded_path(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"SECRETS_DIR": "~/absent"}
        )

        self.assert_rejected(result, str(self.workspace.home / "absent" / "db_root_password"))


if __name__ == "__main__":
    unittest.main()
