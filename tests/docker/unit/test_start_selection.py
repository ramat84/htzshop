from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path
from typing import Any, Final

from unit.harness import Call
from unit.start_case import (
    DEV_ARGUMENTS,
    DOTENV_ARGUMENTS,
    LINE_FALLBACK,
    LINE_GVISOR,
    LINE_NONE,
    REQUIRED,
    StartTestCase,
)

MODE_NAMES: Final[tuple[str, ...]] = (
    "COMPOSE_PROFILES",
    "LLM_UPSTREAM_INTERNAL",
    "LLM_UPSTREAM_GATEWAY_MODE",
)
SANDBOX_LINES: Final[tuple[str, ...]] = (LINE_NONE, LINE_GVISOR, LINE_FALLBACK)
HOSTILE_ARGUMENTS: Final[tuple[str, ...]] = (
    "--wait-timeout",
    "600",
    "with space",
    "$(touch pwned)",
    "*",
    "",
    "a;b&&c",
    "--dev",
    "שלום mixed",
)


class SelectionTestCase(StartTestCase):
    def sandbox_lines(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        return [line for line in result.stdout.splitlines() if line.startswith("sandbox:")]

    def assert_host_start(
        self, result: subprocess.CompletedProcess[str], line: str, runtime: str
    ) -> None:
        self.assert_status(result, 0)
        self.assertEqual([line], self.sandbox_lines(result))
        self.assertEqual([], self.workspace.calls("sandbox-stub"))
        order: list[str] = [
            call.subcommand
            for call in self.workspace.calls("docker")
            if call.subcommand in ("down", "up")
        ]
        self.assertEqual(["down", "up"], order)
        for subcommand in order:
            call: Call = self.only_call(subcommand)
            self.assertEqual(runtime, call.environment.get("CONTAINER_RUNTIME"), subcommand)
            self.assertEqual(str(self.workspace.repository), call.directory)

    def assert_fallback(self, result: subprocess.CompletedProcess[str]) -> Call:
        self.assert_status(result, 0)
        self.assertEqual([LINE_FALLBACK], self.sandbox_lines(result))
        self.assert_no_host_start()
        return self.sandbox_call()


class UnsandboxedRowTests(SelectionTestCase):
    def test_explicit_runc_in_environment_starts_unsandboxed(self) -> None:
        self.engine("runsc", "runc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runc"}
        )

        self.assert_host_start(result, LINE_NONE, "runc")

    def test_explicit_runc_in_dotenv_starts_unsandboxed(self) -> None:
        self.engine("runsc", "runc")
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=runc\n")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_host_start(result, LINE_NONE, "runc")

    def test_explicit_runc_needs_no_runtime_query(self) -> None:
        self.engine(status=1)

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runc"}
        )

        self.assert_host_start(result, LINE_NONE, "runc")


class GvisorRowTests(SelectionTestCase):
    def test_listed_runsc_starts_under_gvisor(self) -> None:
        for label, environment in (
            ("unset", {}),
            ("empty", {"CONTAINER_RUNTIME": ""}),
            ("explicit", {"CONTAINER_RUNTIME": "runsc"}),
        ):
            with self.subTest(runtime_setting=label):
                self.workspace.forget_calls()
                self.engine("io.containerd.runc.v2", "runc", "runsc")

                result: subprocess.CompletedProcess[str] = self.start(
                    "--dev", environment=environment
                )

                self.assert_host_start(result, LINE_GVISOR, "runsc")

    def test_runtime_query_matches_the_design(self) -> None:
        self.engine("runsc")

        self.start("--dev")

        self.assertEqual(
            ["info", "--format", "{{range $name, $_ := .Runtimes}}{{println $name}}{{end}}"],
            self.only_call("info").arguments,
        )


class FallbackRowTests(SelectionTestCase):
    def test_runtime_list_without_exact_runsc_falls_back(self) -> None:
        lists: tuple[tuple[str, ...], ...] = (
            (),
            ("runc",),
            ("runc", "runsc-nightly"),
            ("kata-runsc",),
            (" runsc",),
            ("runsc ",),
            ("RUNSC",),
        )
        for runtimes in lists:
            with self.subTest(runtimes=runtimes):
                self.workspace.forget_calls()
                self.engine(*runtimes)

                result: subprocess.CompletedProcess[str] = self.start("--dev")

                self.assert_fallback(result)

    def test_unreachable_engine_falls_back_even_if_it_printed_runsc(self) -> None:
        self.engine("runsc", status=1)

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_fallback(result)

    def test_explicit_runsc_without_runsc_never_starts_unsandboxed(self) -> None:
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start(
            "--dev", environment={"CONTAINER_RUNTIME": "runsc"}
        )

        self.assert_fallback(result)

    def test_all_arguments_reach_the_sandbox_script_unchanged(self) -> None:
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start("--dev", *HOSTILE_ARGUMENTS)

        call: Call = self.assert_fallback(result)
        self.assertEqual(["--dev", *HOSTILE_ARGUMENTS], call.arguments)
        self.assertFalse((self.workspace.repository / "pwned").exists())

    def test_no_arguments_reach_the_sandbox_script_as_none(self) -> None:
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start(environment=REQUIRED)

        self.assertEqual([], self.assert_fallback(result).arguments)

    def test_sandbox_script_exit_status_is_returned(self) -> None:
        self.engine("runc")
        for status in (1, 2, 3):
            with self.subTest(status=status):
                self.workspace.configure(**{"sandbox-stub": {"status": status}})

                result: subprocess.CompletedProcess[str] = self.start("--dev")

                self.assert_status(result, status)
                self.assert_no_host_start()

    def test_fallback_needs_no_resolver_setting_outside_dev(self) -> None:
        self.engine("runc")

        result: subprocess.CompletedProcess[str] = self.start(environment=REQUIRED)

        self.assert_fallback(result)


class HostComposeCallTests(SelectionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.engine("runsc")

    def test_dev_commands_use_the_dev_environment_file(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)
        self.assertEqual(
            ["compose", *DEV_ARGUMENTS, "down", "--remove-orphans"],
            self.only_call("down").arguments,
        )
        self.assertEqual(
            ["compose", *DEV_ARGUMENTS, "up", "--build", "--wait"],
            self.only_call("up").arguments,
        )

    def test_commands_outside_dev_take_down_with_dev_file_and_start_without(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={**REQUIRED, "CONTAINER_RUNTIME": "runc"}
        )

        self.assert_status(result, 0)
        self.assertEqual(
            ["compose", *DEV_ARGUMENTS, "down", "--remove-orphans"],
            self.only_call("down").arguments,
        )
        self.assertEqual("dev", self.only_call("down").environment["COMPOSE_PROFILES"])
        self.assertEqual(
            ["compose", "up", "--build", "--wait"], self.only_call("up").arguments
        )

    def test_dotenv_file_precedes_the_dev_file(self) -> None:
        self.workspace.write_file(".env", "WEB_PORT=18241\n")

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 0)
        self.assertEqual(
            ["compose", *DOTENV_ARGUMENTS, *DEV_ARGUMENTS, "down", "--remove-orphans"],
            self.only_call("down").arguments,
        )
        self.assertEqual(
            ["compose", *DOTENV_ARGUMENTS, *DEV_ARGUMENTS, "up", "--build", "--wait"],
            self.only_call("up").arguments,
        )

    def test_dotenv_file_is_passed_outside_dev(self) -> None:
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=runc\n")

        result: subprocess.CompletedProcess[str] = self.start(environment=REQUIRED)

        self.assert_status(result, 0)
        self.assertEqual(
            ["compose", *DOTENV_ARGUMENTS, "up", "--build", "--wait"],
            self.only_call("up").arguments,
        )

    def test_further_arguments_are_appended_unchanged(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start("--dev", *HOSTILE_ARGUMENTS)

        self.assert_status(result, 0)
        self.assertEqual(
            ["compose", *DEV_ARGUMENTS, "up", "--build", "--wait", *HOSTILE_ARGUMENTS],
            self.only_call("up").arguments,
        )
        self.assertFalse((self.workspace.repository / "pwned").exists())

    def test_dev_flag_after_another_argument_does_not_select_dev(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start("--no-color", "--dev")

        self.assert_rejected(result, "AWS_REGION")

    def test_start_from_another_directory_runs_in_repository_root(self) -> None:
        relative: str = os.path.relpath(
            self.workspace.repository / "scripts" / "start.sh", self.workspace.home
        )
        for script in (str(self.workspace.repository / "scripts" / "start.sh"), relative):
            with self.subTest(script=script):
                self.workspace.forget_calls()

                result: subprocess.CompletedProcess[str] = self.workspace.run(
                    [script, "--dev"], directory=self.workspace.home
                )

                self.assert_host_start(result, LINE_GVISOR, "runsc")

    def test_failing_down_exits_1_and_does_not_start(self) -> None:
        self.workspace.configure(docker={"down_status": 7})

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 1)
        self.assertRegex(result.stderr, r"(?m)^error: .*down")
        self.assertEqual([], self.workspace.engine_calls("up"))

    def test_failing_up_exits_1_without_fallback(self) -> None:
        self.workspace.configure(docker={"up_status": 1})

        result: subprocess.CompletedProcess[str] = self.start("--dev")

        self.assert_status(result, 1)
        self.assertEqual([], self.workspace.calls("sandbox-stub"))
        self.assertEqual("runsc", self.only_call("up").environment["CONTAINER_RUNTIME"])

    def test_script_never_removes_volumes(self) -> None:
        self.start("--dev")

        down: list[str] = self.only_call("down").arguments
        self.assertNotIn("--volumes", down)
        self.assertNotIn("-v", down)


class ModeIsolationTests(SelectionTestCase):
    def effective_configuration(self) -> dict[str, Any]:
        call: Call = self.only_call("up")
        position: int = call.arguments.index("up")
        rendered: subprocess.CompletedProcess[str] = self.workspace.render(
            call.arguments[1:position], call.environment
        )
        self.assert_status(rendered, 0)
        configuration: dict[str, Any] = json.loads(rendered.stdout)
        return configuration

    def start_with_hostile_modes(
        self, *arguments: str, dotenv: str, shell: dict[str, str]
    ) -> dict[str, Any]:
        self.engine("runsc")
        self.workspace.write_file("resolver", "nameserver 192.0.2.53\n")
        self.workspace.write_file(".env", f"{dotenv}LLM_API_RESOLV_CONF=./resolver\n")
        result: subprocess.CompletedProcess[str] = self.start(
            *arguments, environment=shell
        )
        self.assert_status(result, 0)
        return self.effective_configuration()

    def test_shell_and_dotenv_mode_variables_cannot_enable_dev(self) -> None:
        configuration: dict[str, Any] = self.start_with_hostile_modes(
            dotenv="COMPOSE_PROFILES=dev\nLLM_UPSTREAM_INTERNAL=true\n"
            "LLM_UPSTREAM_GATEWAY_MODE=isolated\n",
            shell={
                **REQUIRED,
                "COMPOSE_PROFILES": "dev",
                "LLM_UPSTREAM_INTERNAL": "true",
                "LLM_UPSTREAM_GATEWAY_MODE": "isolated",
            },
        )

        self.assertNotIn("aws-emulator", configuration["services"])
        environment: dict[str, str] = configuration["services"]["llm-api"]["environment"]
        self.assertNotIn("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", environment)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", environment)
        network: dict[str, Any] = configuration["networks"]["llm_upstream"]
        self.assertFalse(network.get("internal", False))
        self.assertEqual(
            "nat", network["driver_opts"]["com.docker.network.bridge.gateway_mode_ipv4"]
        )

    def test_shell_mode_variables_are_exported_for_a_start_outside_dev(self) -> None:
        self.start_with_hostile_modes(
            dotenv="", shell={**REQUIRED, "COMPOSE_PROFILES": "dev"}
        )

        environment: dict[str, str] = self.only_call("up").environment
        self.assertEqual(
            ["", "false", "nat"], [environment.get(name) for name in MODE_NAMES]
        )

    def test_shell_and_dotenv_mode_variables_cannot_weaken_dev(self) -> None:
        configuration: dict[str, Any] = self.start_with_hostile_modes(
            "--dev",
            dotenv="COMPOSE_PROFILES=other\nLLM_UPSTREAM_INTERNAL=false\n",
            shell={
                "COMPOSE_PROFILES": "other",
                "LLM_UPSTREAM_INTERNAL": "false",
                "LLM_UPSTREAM_GATEWAY_MODE": "nat",
            },
        )

        self.assertIn("aws-emulator", configuration["services"])
        network: dict[str, Any] = configuration["networks"]["llm_upstream"]
        self.assertTrue(network.get("internal"))
        self.assertEqual(
            "isolated",
            network["driver_opts"]["com.docker.network.bridge.gateway_mode_ipv4"],
        )
        for name in MODE_NAMES:
            self.assertNotIn(name, self.only_call("up").environment)

    def test_every_service_of_the_started_configuration_uses_runsc(self) -> None:
        configuration: dict[str, Any] = self.start_with_hostile_modes(
            "--dev", dotenv="CONTAINER_RUNTIME=\n", shell={}
        )

        runtimes: set[str] = {
            service["runtime"] for service in configuration["services"].values()
        }
        self.assertEqual({"runsc"}, runtimes)


class ResolverTests(SelectionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.engine("runsc")

    def start_with_resolver(
        self, value: str, *arguments: str
    ) -> subprocess.CompletedProcess[str]:
        return self.start(*arguments, environment={**REQUIRED, "LLM_API_RESOLV_CONF": value})

    def assert_resolver_rejected(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assert_status(result, 2)
        self.assertRegex(result.stderr, r"(?m)^error: .*LLM_API_RESOLV_CONF")
        self.assert_nothing_started()

    def test_unset_or_empty_resolver_is_rejected(self) -> None:
        for label, environment in (
            ("unset", REQUIRED),
            ("empty", {**REQUIRED, "LLM_API_RESOLV_CONF": ""}),
        ):
            with self.subTest(setting=label):
                self.assert_resolver_rejected(self.start(environment=environment))

    def test_missing_file_or_directory_is_rejected(self) -> None:
        for value in ("./no-such-file", str(self.workspace.home), "/dev/null"):
            with self.subTest(value=value):
                self.assert_resolver_rejected(self.start_with_resolver(value))

    @unittest.skipIf(os.geteuid() == 0, "root can read a file of mode 000")
    def test_unreadable_file_is_rejected(self) -> None:
        file: Path = self.workspace.write_file("resolver", "nameserver 192.0.2.53\n")
        file.chmod(0o000)

        self.assert_resolver_rejected(self.start_with_resolver("./resolver"))

    def test_committed_resolver_file_is_rejected(self) -> None:
        self.assert_resolver_rejected(
            self.start_with_resolver("./docker/llm-api/resolv.conf")
        )

    def test_file_without_external_ipv4_nameserver_is_rejected(self) -> None:
        contents: tuple[str, ...] = (
            "",
            "\n\n",
            "nameserver 127.0.0.1\n",
            "nameserver 127.0.0.53\nnameserver 127.255.255.254\n",
            "# nameserver 192.0.2.53\n",
            "#nameserver 192.0.2.53\n",
            "; nameserver 192.0.2.53\n",
            "search 192.0.2.53\noptions ndots:0\n",
            "nameserver\n192.0.2.53\n",
            "nameserver 2001:db8::53\n",
            "nameserver ::1\n",
            "nameserver dns.example.test\n",
            "nameserver 256.0.0.1\n",
            "nameserver 192.0.2\n",
            "nameserver 192.0.2.53.1\n",
            "nameserver 192.0.2.53:53\n",
            "nameservers 192.0.2.53\n",
        )
        for content in contents:
            with self.subTest(content=content):
                self.workspace.write_file("resolver", content)

                self.assert_resolver_rejected(self.start_with_resolver("./resolver"))

    def test_file_with_external_ipv4_nameserver_is_accepted(self) -> None:
        contents: tuple[str, ...] = (
            "nameserver 192.0.2.53\n",
            "nameserver 192.0.2.53",
            "# generated\nnameserver 127.0.0.53\nnameserver 10.0.0.1\nsearch lan\n",
            "nameserver\t192.0.2.53\n",
            "nameserver    192.0.2.53   \n",
            "nameserver 2001:db8::53\nnameserver 255.255.255.254\n",
            "options ndots:0\nnameserver 1.2.3.4",
            "nameserver 128.0.0.1\n",
        )
        for content in contents:
            with self.subTest(content=content):
                self.workspace.forget_calls()
                self.workspace.write_file("resolver", content)

                result: subprocess.CompletedProcess[str] = self.start_with_resolver(
                    "./resolver"
                )

                self.assert_host_start(result, LINE_GVISOR, "runsc")

    def test_resolver_from_dotenv_with_spaces_in_path_is_accepted(self) -> None:
        self.workspace.write_file("my dns/resolver", "nameserver 192.0.2.53\n")
        self.workspace.write_file(".env", 'LLM_API_RESOLV_CONF="./my dns/resolver"\n')

        result: subprocess.CompletedProcess[str] = self.start(environment=REQUIRED)

        self.assert_host_start(result, LINE_GVISOR, "runsc")

    def test_environment_resolver_wins_over_dotenv(self) -> None:
        self.workspace.write_file("good", "nameserver 192.0.2.53\n")
        self.workspace.write_file(".env", "LLM_API_RESOLV_CONF=./good\n")

        self.assert_resolver_rejected(self.start_with_resolver("./no-such-file"))

    def test_dev_ignores_an_unusable_resolver(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start_with_resolver(
            "./no-such-file", "--dev"
        )

        self.assert_host_start(result, LINE_GVISOR, "runsc")

    def test_explicit_runc_ignores_an_unusable_resolver(self) -> None:
        result: subprocess.CompletedProcess[str] = self.start(
            environment={**REQUIRED, "CONTAINER_RUNTIME": "runc"}
        )

        self.assert_host_start(result, LINE_NONE, "runc")


if __name__ == "__main__":
    unittest.main()
