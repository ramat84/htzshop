from __future__ import annotations

from unit.harness import WorkspaceTestCase


class LlmEntrypointTests(WorkspaceTestCase):
    def test_service_listener_uses_wildcard_only_when_no_address_is_set(self) -> None:
        entrypoint = self.workspace.repository / "docker/llm-api/entrypoint"
        command = self.workspace.install_shim("uvicorn-fake")
        for settings, expected in (({}, "0.0.0.0"), ({"LISTEN_ADDRESS": "10.0.2.11"}, "10.0.2.11")):
            with self.subTest(settings=settings):
                self.workspace.forget_calls()
                result = self.workspace.run([entrypoint, command, "--port", "8000"], settings)
                self.assert_status(result, 0)
                self.assertEqual(
                    ["--port", "8000", "--host", expected],
                    self.workspace.calls("uvicorn-fake")[0].arguments,
                )

    def test_service_failure_is_propagated(self) -> None:
        entrypoint = self.workspace.repository / "docker/llm-api/entrypoint"
        command = self.workspace.install_shim("uvicorn-fake")
        self.workspace.configure(**{"uvicorn-fake": {"status": 23}})
        self.assert_status(self.workspace.run([entrypoint, command]), 23)
