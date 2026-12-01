from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, ClassVar, Final

import support
from regression import isolation, probes

REGION: Final[str] = "eu-central-1"
MODEL_ID: Final[str] = "htzt.regression-model-v1:0"
HOST_ONLY_VARIABLES: Final[dict[str, str]] = {
    "AWS_ACCESS_KEY_ID": "htzt-host-access-key",
    "AWS_SECRET_ACCESS_KEY": "htzt-host-secret-key",
    "AWS_SESSION_TOKEN": "htzt-host-session-token",
    "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "http://htzt-host-endpoint.invalid",
}
DATA_MARKER: Final[str] = "/var/lib/mysql/htzt-regression-marker"
COMMITTED_RESOLVER: Final[Path] = support.REPOSITORY / "docker" / "llm-api" / "resolv.conf"


def environment_of(stack: support.Stack, service: str) -> dict[str, str]:
    entries: list[str] = stack.inspect(service)["Config"]["Env"]
    return {name: value for name, _, value in (entry.partition("=") for entry in entries)}


class NonDevIsolationScenarios(isolation.IsolationScenarios):
    DEV: ClassVar[bool] = False
    resolver: ClassVar[Path | None] = None
    dev_services_before: ClassVar[frozenset[str]]
    dev_upstream_id: ClassVar[str]

    @classmethod
    def start_stack(cls) -> None:
        cls.stack.up()
        cls.dev_services_before = probes.project_services()
        cls.dev_upstream_id = probes.inspect_network(cls.stack, "llm_upstream")["Id"]
        written: subprocess.CompletedProcess[str] = cls.stack.execute(
            "db", "sh", "-c", f"echo kept > {DATA_MARKER}"
        )
        if written.returncode != 0:
            raise AssertionError(f"expected to write the data marker: {written.stderr}")
        cls.stack.compose("down", "--remove-orphans", timeout=300, check=True)
        cls.stack.dev = False
        cls.stack.settings.update(
            {**HOST_ONLY_VARIABLES, "AWS_REGION": REGION, "BEDROCK_MODEL_ID": MODEL_ID}
        )
        if cls.resolver is not None:
            cls.stack.settings["LLM_API_RESOLV_CONF"] = str(cls.resolver)
        cls.stack.up()

    def test_switch_dev_to_non_dev_after_down_removes_emulator_and_keeps_data(self) -> None:
        upstream: dict[str, Any] = probes.inspect_network(self.stack, "llm_upstream")
        marker: str = probes.execute_checked(self.stack, "db", ["cat", DATA_MARKER])

        self.assertEqual(self.dev_services_before, frozenset(support.DEV_SERVICES))
        self.assertEqual(probes.project_services(), frozenset(support.SERVICES))
        self.assertNotEqual(upstream["Id"], self.dev_upstream_id)
        self.assertFalse(upstream["Internal"], "llm_upstream is still internal")
        self.assertEqual(marker.strip(), "kept")

    def test_health_non_dev_stack_has_all_four_containers_healthy(self) -> None:
        health: dict[str, str] = {
            service: self.stack.inspect(service)["State"]["Health"]["Status"]
            for service in self.services
        }

        self.assertEqual(health, dict.fromkeys(support.SERVICES, "healthy"))

    def test_settings_non_dev_llm_api_receives_only_region_and_model(self) -> None:
        environment: dict[str, str] = environment_of(self.stack, "llm-api")

        self.assertEqual(
            {name: value for name, value in environment.items() if name.startswith("AWS_")},
            {"AWS_REGION": REGION},
        )
        self.assertEqual(environment.get("BEDROCK_MODEL_ID"), MODEL_ID)

    def test_settings_non_dev_containers_receive_no_host_credential_or_endpoint(self) -> None:
        for service in self.services:
            with self.subTest(service=service):
                environment: dict[str, str] = environment_of(self.stack, service)
                running: str = probes.execute_checked(self.stack, service, ["env"])

                self.assertEqual(set(environment) & set(HOST_ONLY_VARIABLES), set())
                for value in HOST_ONLY_VARIABLES.values():
                    self.assertNotIn(value, running)

    def test_emulator_non_dev_llm_api_has_no_host_entry_or_name_for_it(self) -> None:
        extra_hosts: list[str] = self.stack.inspect("llm-api")["HostConfig"]["ExtraHosts"]

        self.assertEqual(
            [entry for entry in extra_hosts if "emulator" in entry], [], str(extra_hosts)
        )
        self.assertIsNone(probes.resolve_in(self.stack, "llm-api", "aws-emulator"))

    def test_resolver_non_dev_llm_api_mounts_selected_file_read_only(self) -> None:
        mounts: list[dict[str, Any]] = self.stack.inspect("llm-api")["Mounts"]
        resolver: list[tuple[Path, bool]] = [
            (Path(mount["Source"]).resolve(), mount["RW"])
            for mount in mounts
            if mount["Destination"] == "/etc/resolv.conf"
        ]
        selected: Path = self.resolver or COMMITTED_RESOLVER

        self.assertEqual(resolver, [(selected.resolve(), False)])

    def test_egress_non_dev_llm_api_resolves_public_name_and_connects_to_it(self) -> None:
        target: probes.PublicTarget = self.public_target()

        resolved: str | None = probes.resolve_in(self.stack, "llm-api", target.name)
        connected: frozenset[str] = probes.probe_from(
            self.stack, "llm-api", (target.name,), 443
        )

        self.assertIsNotNone(resolved, f"llm-api cannot resolve {target.name}")
        self.assertEqual(connected, {target.name}, "llm-api has no outbound path")
