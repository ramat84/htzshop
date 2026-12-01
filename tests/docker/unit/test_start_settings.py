from __future__ import annotations

from unit.start_case import StartTestCase


class HostSettingsTests(StartTestCase):
    def test_multiline_unrelated_dotenv_value_cannot_disable_sandbox(self) -> None:
        self.workspace.write_file(
            ".env", "CONTAINER_RUNTIME=runsc\nOPENAI_COMPATIBLE_API_KEY='one\ncontainer_runtime: runc\n'\n"
        )
        self.engine("runsc")
        self.assert_status(self.start(), 0)
        self.assertIn("docker-compose.runsc.yml", self.only_call("up").arguments)

    def test_dotenv_is_not_executed_as_shell_code(self) -> None:
        self.workspace.write_file(".env", "IGNORED_SETTING='$(touch unexpected)'\n")
        self.assert_status(self.start(), 0)
        self.assertFalse((self.workspace.repository / "unexpected").exists())
