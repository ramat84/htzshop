from __future__ import annotations

import subprocess
import unittest
from typing import Any, ClassVar, Final

import support
from regression import non_dev, probes

MISSING_RESOLVER_ERROR: Final[str] = "error: missing required setting LLM_API_RESOLV_CONF"
NO_RESOLVER: Final[str] = (
    "the test host has no readable resolver file with a non-loopback IPv4 nameserver, "
    "which the design requires under gVisor outside dev"
)


class RunscNonDevIsolationTest(non_dev.NonDevIsolationScenarios):
    RUNTIME: ClassVar[str] = "runsc"

    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = probes.usable_resolver()
        if cls.resolver is None:
            raise unittest.SkipTest(NO_RESOLVER)
        super().setUpClass()


class RuncNonDevIsolationTest(non_dev.NonDevIsolationScenarios):
    RUNTIME: ClassVar[str] = "runc"


class RunscNonDevWithoutResolverTest(unittest.TestCase):
    stack: ClassVar[support.Stack]
    started: ClassVar[subprocess.CompletedProcess[str]]

    @classmethod
    def setUpClass(cls) -> None:
        if "runsc" not in support.engine_runtimes():
            raise unittest.SkipTest("the engine does not list the runtime runsc")
        cls.stack = support.Stack(
            probes.PROJECT,
            probes.SUBNET_PREFIX,
            probes.WEB_PORT,
            dev=False,
            runtime="runsc",
            settings={"AWS_REGION": non_dev.REGION, "BEDROCK_MODEL_ID": non_dev.MODEL_ID},
        )
        cls.addClassCleanup(cls.stack.destroy)
        cls.started = cls.stack.compose(
            "up", "--build", "--wait", "--wait-timeout", "120", timeout=660
        )

    def test_resolver_missing_under_gvisor_start_fails(self) -> None:
        self.assertNotEqual(
            self.started.returncode, 0, f"start succeeded:\n{self.started.stderr[-2000:]}"
        )

    def test_resolver_missing_under_gvisor_llm_api_log_names_setting(self) -> None:
        logs: str = self.stack.compose("logs", "llm-api", check=True).stdout

        self.assertIn(MISSING_RESOLVER_ERROR, logs)

    def test_resolver_missing_under_gvisor_llm_api_unhealthy_and_web_not_running(
        self,
    ) -> None:
        llm_api: dict[str, Any] = self.stack.inspect("llm-api")["State"]
        running: list[str] = self.stack.compose(
            "ps", "--services", "--status", "running", check=True
        ).stdout.split()

        self.assertNotEqual(llm_api["Health"]["Status"], "healthy")
        self.assertNotIn("web", running)
