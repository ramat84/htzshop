from __future__ import annotations

import json
import subprocess
import unittest
from typing import Any, Final

import support
from unit.harness import WorkspaceTestCase, require_compose

DEV: Final[list[str]] = ["--env-file", support.DEV_ENV_FILE]


class ComposeSettingTests(WorkspaceTestCase):
    def setUp(self) -> None:
        require_compose()
        super().setUp()

    def render(
        self, arguments: list[str], environment: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        return self.workspace.render(arguments, environment)

    def services(self, arguments: list[str], environment: dict[str, str]) -> dict[str, Any]:
        result: subprocess.CompletedProcess[str] = self.render(arguments, environment)
        self.assert_status(result, 0)
        services: dict[str, Any] = json.loads(result.stdout)["services"]
        return services

    def test_missing_or_empty_required_setting_fails_naming_it(self) -> None:
        for name in ("AWS_REGION", "BEDROCK_MODEL_ID"):
            for environment in ({}, {name: ""}):
                with self.subTest(name=name, environment=environment):
                    others: dict[str, str] = {"AWS_REGION": "r", "BEDROCK_MODEL_ID": "m"}
                    others.pop(name)

                    result: subprocess.CompletedProcess[str] = self.render(
                        [], {**others, **environment}
                    )

                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(name, result.stderr)

    def test_dev_renders_without_region_and_model_using_defaults(self) -> None:
        services: dict[str, Any] = self.services(DEV, {})

        environment: dict[str, str] = services["llm-api"]["environment"]
        self.assertEqual("us-east-1", environment["AWS_REGION"])
        self.assertEqual("amazon.nova-lite-v1:0", environment["BEDROCK_MODEL_ID"])
        self.assertIn("aws-emulator", services)

    def test_default_runtime_is_runsc_in_every_mode(self) -> None:
        required: dict[str, str] = {"AWS_REGION": "r", "BEDROCK_MODEL_ID": "m"}
        for arguments, environment in (([], required), (DEV, {})):
            with self.subTest(arguments=arguments):
                services: dict[str, Any] = self.services(arguments, environment)

                self.assertEqual({"runsc"}, {item["runtime"] for item in services.values()})

    def test_only_runc_overrides_the_runtime_and_it_is_explicit(self) -> None:
        services: dict[str, Any] = self.services(DEV, {"CONTAINER_RUNTIME": "runc"})

        self.assertEqual({"runc"}, {item["runtime"] for item in services.values()})

    def test_profile_dev_alone_does_not_select_dev_mode(self) -> None:
        required: dict[str, str] = {"AWS_REGION": "r", "BEDROCK_MODEL_ID": "m"}

        services: dict[str, Any] = self.services(["--profile", "dev"], required)

        environment: dict[str, str] = services["aws-emulator"]["environment"]
        self.assertNotEqual("dev/true", environment["DEV_MODE_CHECK"])
        self.assertNotIn("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", services["llm-api"]["environment"])

    def test_dev_marker_is_rendered_only_by_the_dev_file(self) -> None:
        services: dict[str, Any] = self.services(DEV, {})

        self.assertEqual("dev/true", services["aws-emulator"]["environment"]["DEV_MODE_CHECK"])


if __name__ == "__main__":
    unittest.main()
