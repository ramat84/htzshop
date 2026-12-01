from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import KVM_DEVICE, Call
from unit.sandbox_case import (
    BoundedCallTestCase,
    DEFAULT_SPECIFICATION,
    DEFAULT_TEMPLATE,
    MARKER,
    NAME,
    SCRIPT,
    SandboxTestCase,
)

MISSING_RUNSC: Final[str] = "missing: gVisor runtime runsc on the Docker engine"
FORWARDED: Final[tuple[str, ...]] = (
    "WEB_PORT",
    "WEB_BIND_ADDRESS",
    "SUBNET_PREFIX",
    "AWS_REGION",
    "BEDROCK_MODEL_ID",
)
HOSTILE_VALUES: Final[tuple[str, ...]] = (
    "a b",
    "x;touch${IFS}pwned",
    "$(touch pwned)",
    "`touch pwned`",
    "a'b",
    'a"b',
    "a\\b",
    "a\nCONTAINER_RUNTIME=runsc",
    "a\r",
    "a\tb",
    "a=b",
    "a#b",
    "${HOME}",
    "a|b",
    "a&b",
    "a>b",
    "*",
    "a,b",
    "a@b",
    " ",
    "אב",
)
NON_ASCII_VALUES: Final[tuple[str, ...]] = (
    "éu-west-1",
    "8080²",
    "５０",
    "straße",
)


class MissingItemTests(SandboxTestCase):
    def missing_lines(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        return [line for line in result.stderr.splitlines() if line.startswith("missing: ")]

    def assert_unavailable(
        self, result: subprocess.CompletedProcess[str], *fragments: str
    ) -> None:
        self.assert_status(result, 3)
        self.assertIn(
            "error: no sandbox available, nothing was started", result.stderr.splitlines()
        )
        lines: list[str] = self.missing_lines(result)
        self.assertEqual(MISSING_RUNSC, lines[0] if lines else "")
        self.assertEqual(1 + len(fragments), len(lines), f"unexpected items: {lines}")
        for line, fragment in zip(lines[1:], fragments):
            self.assertIn(fragment, line)
        self.assertEqual("", result.stdout)
        self.assert_nothing_created()
        self.assert_not_started()

    def inaccessible_kvm(self, replacement: Path, system: str = "Linux") -> None:
        self.workspace.install_shim("uname")
        self.workspace.configure(uname={"system": system})
        self.workspace.rewrite(f"scripts/{SCRIPT}", {KVM_DEVICE: str(replacement)})

    def test_absent_sbx_is_named(self) -> None:
        (self.workspace.shims / "sbx").unlink()

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_unavailable(result, "sbx on PATH")

    def test_failing_sbx_listing_reports_its_message_and_the_login_step(self) -> None:
        self.workspace.configure(
            sbx={
                "failures": [
                    {"match": "ls -q", "message": "not signed in\nrun the sign-in first"}
                ]
            }
        )

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_unavailable(result, "not signed in")
        self.assertIn("run the sign-in first", self.missing_lines(result)[1])
        self.assertIn("sbx login", self.missing_lines(result)[1])
        self.assertEqual(["ls"], self.sbx_verbs(), "expected no sign-in attempt")

    def test_absent_kvm_device_on_linux_is_named(self) -> None:
        self.inaccessible_kvm(self.workspace.root / "no-kvm")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_unavailable(result, str(self.workspace.root / "no-kvm"))

    def test_kvm_device_without_write_access_is_named(self) -> None:
        device: Path = self.workspace.root / "read-only-kvm"
        device.touch()
        device.chmod(0o400)
        self.inaccessible_kvm(device)
        if device.stat().st_uid == 0:
            self.skipTest("root has write access to a file of mode 400")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_unavailable(result, str(device))

    def test_every_missing_item_is_listed_together(self) -> None:
        self.inaccessible_kvm(self.workspace.root / "no-kvm")
        (self.workspace.shims / "sbx").unlink()

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_unavailable(result, "sbx on PATH", "no-kvm")

    def test_kvm_is_not_required_on_other_systems(self) -> None:
        self.inaccessible_kvm(self.workspace.root / "no-kvm", system="Darwin")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)

    def test_missing_items_win_over_invalid_forwarded_settings(self) -> None:
        (self.workspace.shims / "sbx").unlink()

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"WEB_PORT": "a b"}
        )

        self.assert_unavailable(result, "sbx on PATH")


class ForwardedSettingTests(SandboxTestCase):
    def assert_setting_rejected(
        self, result: subprocess.CompletedProcess[str], name: str
    ) -> None:
        self.assert_status(result, 2)
        self.assertRegex(result.stderr, rf"(?m)^error: .*{name}")
        self.assert_nothing_created()
        self.assert_not_started()
        self.assertEqual([], list(self.workspace.root.rglob("pwned")))

    def test_hostile_value_exits_2_naming_the_setting(self) -> None:
        for name in FORWARDED:
            for value in HOSTILE_VALUES:
                with self.subTest(name=name, value=value):
                    self.workspace.forget_calls()

                    result: subprocess.CompletedProcess[str] = self.start(
                        environment={name: value}
                    )

                    self.assert_setting_rejected(result, name)

    def test_non_ascii_letters_and_digits_are_rejected_in_a_utf8_locale(self) -> None:
        for locale in ("C.UTF-8", "en_US.UTF-8"):
            for value in NON_ASCII_VALUES:
                with self.subTest(locale=locale, value=value):
                    self.workspace.forget_calls()

                    result: subprocess.CompletedProcess[str] = self.start(
                        environment={"LANG": locale, "AWS_REGION": value}
                    )

                    self.assertEqual(
                        2,
                        result.returncode,
                        f"expected {value!r} to be refused under {locale}, "
                        f"got exit {result.returncode}",
                    )

    def test_every_documented_character_is_accepted(self) -> None:
        values: dict[str, str] = {
            "AWS_REGION": "ABCXYZabcxyz0189._:/-",
            "BEDROCK_MODEL_ID": "arn:aws:bedrock:eu-west-1:0:inference-profile/a.b-v1:0",
            "WEB_BIND_ADDRESS": "0.0.0.0",
            "WEB_PORT": "18241",
            "SUBNET_PREFIX": "10.241",
        }

        result: subprocess.CompletedProcess[str] = self.start(environment=values)

        self.assert_status(result, 0)

    def test_large_valid_value_is_forwarded_whole(self) -> None:
        value: str = "m" * 60000

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"BEDROCK_MODEL_ID": value}
        )

        self.assert_status(result, 0)
        self.assertIn(f"BEDROCK_MODEL_ID={value}\n", self.inner_up().files[".env"])


class CreationTests(SandboxTestCase):
    def creation_commands(self) -> list[list[str]]:
        return [command for command in self.sbx_commands() if command[0] == "create"]

    def test_new_sandbox_is_created_without_a_workspace_and_marked(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        self.assertEqual(
            [["create", "--name", NAME, "--template", DEFAULT_TEMPLATE, "shell"]],
            self.creation_commands(),
        )
        self.assertTrue((self.home() / MARKER).is_file(), "expected the ownership marker")

    def test_default_template_matches_the_documented_example(self) -> None:
        example: str = (self.workspace.repository / ".env.example").read_text()

        self.start()

        self.assertIn(f"# SANDBOX_TEMPLATE={DEFAULT_TEMPLATE}\n", example)
        self.assertIn(DEFAULT_TEMPLATE, self.creation_commands()[0])

    def test_configured_name_and_template_are_used(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={"SANDBOX_NAME": "htzt-unit", "SANDBOX_TEMPLATE": "example/t:1"}
        )

        self.assert_status(result, 0)
        self.assertEqual(
            [["create", "--name", "htzt-unit", "--template", "example/t:1", "shell"]],
            self.creation_commands(),
        )
        self.assertIn(["htzt-unit", DEFAULT_SPECIFICATION], self.published())

    def test_empty_name_and_template_use_the_defaults(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={"SANDBOX_NAME": "", "SANDBOX_TEMPLATE": ""}
        )

        self.assert_status(result, 0)
        self.assertEqual(
            [["create", "--name", NAME, "--template", DEFAULT_TEMPLATE, "shell"]],
            self.creation_commands(),
        )

    def test_hostile_name_and_template_stay_single_arguments(self) -> None:
        name: str = "a b; touch pwned $(touch pwned) *"
        template: str = "-t `touch pwned` ת"

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"SANDBOX_NAME": name, "SANDBOX_TEMPLATE": template}
        )

        self.assert_status(result, 0)
        self.assertEqual(
            [["create", "--name", name, "--template", template, "shell"]],
            self.creation_commands(),
        )
        self.assertEqual([], list(self.workspace.root.rglob("pwned")))

    def test_similar_sandbox_names_do_not_count_as_existing(self) -> None:
        for other in ("htzshop-old", "old-htzshop", "HTZSHOP", "htzsho"):
            self.existing_sandbox(other, marked=False)

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        self.assertEqual(1, len(self.creation_commands()))

    def test_name_is_matched_literally_not_as_a_pattern(self) -> None:
        self.existing_sandbox("htzshop", marked=False)

        result: subprocess.CompletedProcess[str] = self.start(
            environment={"SANDBOX_NAME": "htz.*"}
        )

        self.assert_status(result, 0)
        self.assertEqual("htz.*", self.creation_commands()[0][2])

    def test_failing_creation_exits_3_with_the_sbx_message(self) -> None:
        self.workspace.configure(
            sbx={"failures": [{"match": "create", "message": "policy not chosen"}]}
        )

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 3)
        self.assertIn("policy not chosen", result.stderr)
        self.assertIn(
            "missing: a usable Docker Sandboxes "
            "(sign-in and network policy are the user's own steps)",
            result.stderr.splitlines(),
        )
        self.assertEqual(["ls", "create"], self.sbx_verbs())
        self.assert_not_started()

    def test_failing_marker_exits_1_before_any_further_step(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": MARKER}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*htzshop")
        self.assertEqual(["ls", "create", "exec"], self.sbx_verbs())
        self.assert_not_started()

    def test_existing_marked_sandbox_is_reused(self) -> None:
        self.existing_sandbox()

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        self.assertEqual([], self.creation_commands())
        self.inner_up()

    def test_foreign_sandbox_exits_2_and_is_not_touched(self) -> None:
        home: Path = self.existing_sandbox(marked=False)
        (home / "htzshop").mkdir()
        (home / "htzshop" / "docker-compose.yml").write_text("foreign")

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 2)
        self.assertRegex(result.stderr, r"(?m)^error: .*SANDBOX_NAME")
        self.assertEqual(["ls", "exec"], self.sbx_verbs())
        self.assertEqual(
            ["htzshop", "htzshop/docker-compose.yml"],
            sorted(str(path.relative_to(home)) for path in home.rglob("*")),
        )
        self.assertEqual("foreign", (home / "htzshop" / "docker-compose.yml").read_text())
        self.assert_not_started()

    def test_uninspectable_sandbox_exits_1_and_is_not_touched(self) -> None:
        self.existing_sandbox()
        self.workspace.configure(sbx={"failures": [{"match": MARKER, "status": 125}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertEqual(["ls", "exec"], self.sbx_verbs())
        self.assert_not_started()


class EngineTests(BoundedCallTestCase):
    def info_attempts(self) -> int:
        calls: list[Call] = self.workspace.calls("inner-docker")
        return sum(call.arguments == ["info"] for call in calls)

    def test_sandbox_is_kept_running_before_the_engine_is_queried(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        commands: list[list[str]] = self.sbx_commands()
        run: int = commands.index(["run", "--detach", "--name", NAME])
        info: int = commands.index(["exec", NAME, "docker", "info"])
        self.assertLess(run, info)

    def test_failing_run_exits_1(self) -> None:
        self.workspace.configure(sbx={"failures": [{"match": "run --detach"}]})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 1)
        self.assertEqual([], self.workspace.calls("inner-docker"))
        self.assert_not_started()

    def test_late_engine_is_awaited(self) -> None:
        self.shorten_bounds()
        self.workspace.configure(inner={"info_failures": 2})

        result: subprocess.CompletedProcess[str] = self.start()

        self.assert_status(result, 0)
        self.assertEqual(3, self.info_attempts())
        self.inner_up()

    def test_silent_engine_is_abandoned_at_the_deadline_with_exit_3(self) -> None:
        self.shorten_bounds()
        self.workspace.configure(inner={"info_failures": 1000})

        result, elapsed = self.run_limited()

        self.assert_status(result, 3)
        self.assertRegex(
            result.stderr, r"(?m)^error: the engine inside the sandbox was not ready after 120 s$"
        )
        self.assertGreaterEqual(elapsed, 2.5, "expected the wait to last until the deadline")
        self.assertLess(elapsed, self.SLACK)
        self.assertGreaterEqual(self.info_attempts(), 2, "expected the engine to be retried")
        self.assert_not_started()
        self.assertNotIn("rm", self.sbx_verbs())

    def test_old_or_unknown_inner_engine_exits_3(self) -> None:
        self.existing_sandbox()
        for version, status in (
            ("27.5.1", 0),
            ("27.99.99", 0),
            ("9.0.0", 0),
            ("", 0),
            ("unknown", 0),
            ("29.0.0", 1),
        ):
            with self.subTest(version=version, status=status):
                self.workspace.forget_calls()
                self.workspace.configure(
                    inner={"engine_version": version, "engine_status": status}
                )

                result: subprocess.CompletedProcess[str] = self.start()

                self.assert_status(result, 3)
                self.assertRegex(result.stderr, r"(?m)^error: .*Engine 28\.0 or later")
                self.assert_not_started()

    def test_old_or_unknown_inner_compose_exits_3(self) -> None:
        self.existing_sandbox()
        for version, status in (
            ("2.33.0", 0),
            ("2.4.0", 0),
            ("2.32.99", 0),
            ("1.99.99", 0),
            ("2.33", 0),
            ("", 0),
            ("dev", 0),
            ("5.0.0", 1),
        ):
            with self.subTest(version=version, status=status):
                self.workspace.forget_calls()
                self.workspace.configure(
                    inner={"compose_version": version, "compose_status": status}
                )

                result: subprocess.CompletedProcess[str] = self.start()

                self.assert_status(result, 3)
                self.assertRegex(result.stderr, r"(?m)^error: .*Compose 2\.33\.1 or later")
                self.assert_not_started()

    def test_sufficient_inner_versions_are_accepted(self) -> None:
        self.existing_sandbox()
        for engine, compose in (
            ("28.0.0", "2.33.1"),
            ("28.0", "2.34.0"),
            ("v28.09.1", "v2.33.1-desktop.1"),
            ("29.10.0", "5.8.0"),
            ("100.0.0", "2.100.0"),
        ):
            with self.subTest(engine=engine, compose=compose):
                self.workspace.forget_calls()
                self.workspace.configure(
                    inner={"engine_version": engine, "compose_version": compose}
                )

                result: subprocess.CompletedProcess[str] = self.start()

                self.assert_status(result, 0)


if __name__ == "__main__":
    unittest.main()
