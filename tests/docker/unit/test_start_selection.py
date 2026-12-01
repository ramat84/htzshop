from __future__ import annotations

from unit.start_case import StartTestCase


class RuntimeSelectionTests(StartTestCase):
    def test_default_starts_standard_docker_without_runtime_inspection(self) -> None:
        self.engine("runsc", "runc")
        self.assert_status(self.start(), 0)
        self.assertEqual([], self.workspace.engine_calls("info"))
        self.assertEqual(["compose", "up", "--build", "--wait"], self.only_call("up").arguments)
        self.assertEqual([], self.workspace.calls("sandbox-stub"))

    def test_explicit_sandbox_uses_runsc_overlay_for_up_and_down(self) -> None:
        self.engine("runsc", "runc")
        self.assert_status(self.start("--sandbox"), 0)
        for command in ("up", "down"):
            with self.subTest(command=command):
                self.assertIn("docker-compose.runsc.yml", self.only_call(command).arguments)
        self.assertEqual([], self.workspace.calls("sandbox-stub"))

    def test_explicit_sandbox_with_no_exact_runsc_never_starts_on_host(self) -> None:
        self.engine("runsc-other", "runc")
        result = self.start("--sandbox", "--dev", "--wait-timeout", "30")
        self.assert_status(result, 0)
        self.assert_no_host_start()
        self.assertEqual(["--dev", "--wait-timeout", "30"], self.sandbox_call().arguments)

    def test_runsc_setting_with_unreachable_engine_falls_back(self) -> None:
        self.engine("runsc", status=1)
        result = self.start(environment={"CONTAINER_RUNTIME": "runsc"})
        self.assert_status(result, 0)
        self.assert_no_host_start()
        self.assertEqual([], self.sandbox_call().arguments)

    def test_shell_runtime_takes_precedence_over_dotenv(self) -> None:
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=runsc\n")
        self.assert_status(self.start(environment={"CONTAINER_RUNTIME": "runc"}), 0)
        self.assertEqual([], self.workspace.engine_calls("info"))
        self.assertIn(".env", self.only_call("up").arguments)

    def test_dev_forces_keyword_and_network_isolation_even_with_shell_provider(self) -> None:
        self.workspace.write_file(".env", "LLM_PROVIDER=anthropic\n")
        result = self.start("--dev", environment={"LLM_PROVIDER": "anthropic"})
        self.assert_status(result, 0)
        up = self.only_call("up")
        self.assertEqual("keyword", up.environment["LLM_PROVIDER"])
        self.assertEqual("true", up.environment["LLM_UPSTREAM_INTERNAL"])
        self.assertEqual("isolated", up.environment["LLM_UPSTREAM_GATEWAY_MODE"])
        self.assertLess(up.arguments.index(".env"), up.arguments.index("docker/modes/dev.env"))

    def test_compose_is_run_from_repository_and_preserves_extra_options(self) -> None:
        result = self.start("--wait-timeout", "20", directory=self.workspace.home)
        self.assert_status(result, 0)
        up = self.only_call("up")
        self.assertEqual(str(self.workspace.repository), up.directory)
        self.assertEqual(["--wait-timeout", "20"], up.arguments[-2:])
        self.assertEqual(["compose", "down", "--remove-orphans"], self.only_call("down").arguments)

    def test_failing_down_prevents_up(self) -> None:
        self.workspace.configure(docker={"down_status": 11})
        self.assert_status(self.start(), 11)
        self.assertEqual([], self.workspace.engine_calls("up"))
