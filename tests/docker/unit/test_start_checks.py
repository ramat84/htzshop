from __future__ import annotations

from unit.start_case import StartTestCase


class PreflightTests(StartTestCase):
    def test_missing_compose_exits_before_inspection_or_startup(self) -> None:
        self.workspace.configure(docker={"version_status": 1})
        result = self.start("--sandbox")
        self.assert_status(result, 3)
        self.assertIn("Compose", result.stderr)
        self.assertEqual(["version"], [call.subcommand for call in self.workspace.calls("docker")])
        self.assert_nothing_started()

    def test_bad_dotenv_exits_before_inspection_or_startup(self) -> None:
        self.workspace.write_file(".env", "WEB_PORT='unterminated")
        self.assert_rejected(self.start(), "Compose settings")

    def test_invalid_runtime_from_shell_is_rejected(self) -> None:
        self.assert_rejected(self.start(environment={"CONTAINER_RUNTIME": "invalid"}), "CONTAINER_RUNTIME")

    def test_invalid_runtime_from_dotenv_is_rejected(self) -> None:
        self.workspace.write_file(".env", "CONTAINER_RUNTIME=invalid\n")
        self.assert_rejected(self.start(), "CONTAINER_RUNTIME")

    def test_provider_and_root_secret_are_optional_at_startup(self) -> None:
        (self.workspace.repository / "secrets/db_root_password").unlink()
        self.assert_status(self.start(), 0)
        self.only_call("up")

    def test_config_error_does_not_print_credentials(self) -> None:
        secret = "local-test-provider-sentinel"
        self.workspace.configure(docker={"config_failure": f"bad configuration {secret}"})
        result = self.start(environment={"ANTHROPIC_API_KEY": secret})
        self.assert_rejected(result, "Compose settings")
        self.assertNotIn(secret, result.stdout + result.stderr)
