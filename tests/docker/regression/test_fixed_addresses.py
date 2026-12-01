from __future__ import annotations

import json
import unittest
from typing import Any, ClassVar

import support
from regression import isolation, probes


class FixedAddressTest(unittest.TestCase):
    maxDiff = None
    stack: ClassVar[support.Stack]
    snapshots: ClassVar[dict[str, dict[str, dict[str, tuple[str, str]]]]]
    identifiers: ClassVar[dict[str, set[str]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.snapshots = {}
        cls.identifiers = {}
        cls.stack = support.Stack(probes.PROJECT, probes.SUBNET_PREFIX, probes.WEB_PORT)
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.up()
        cls.record("first start")
        cls.stack.up("--force-recreate")
        cls.record("forced re-creation")
        cls.stack.compose("down", "--remove-orphans", timeout=300, check=True)
        cls.stack.up()
        cls.record("down and start")

    @classmethod
    def record(cls, step: str) -> None:
        cls.snapshots[step] = probes.endpoint_snapshot(cls.stack, cls.stack.services)
        cls.identifiers[step] = {
            cls.stack.container_id(service) for service in cls.stack.services
        }

    def assert_recreated_on_documented_addresses(self, step: str, previous: str) -> None:
        self.assertEqual(
            self.identifiers[step] & self.identifiers[previous],
            set(),
            f"expected every container to be new after {step}",
        )
        self.assertEqual(
            self.snapshots[step],
            probes.documented_endpoints(probes.SUBNET_PREFIX, self.stack.services),
        )

    def test_addresses_first_start_match_documented_table(self) -> None:
        self.assertEqual(
            self.snapshots["first start"],
            probes.documented_endpoints(probes.SUBNET_PREFIX, self.stack.services),
        )

    def test_addresses_forced_recreation_keeps_documented_table(self) -> None:
        self.assert_recreated_on_documented_addresses("forced re-creation", "first start")

    def test_addresses_down_and_start_keeps_documented_table(self) -> None:
        self.assert_recreated_on_documented_addresses("down and start", "forced re-creation")


class ChangedRangeIsolationTest(isolation.IsolationScenarios):
    RUNTIME: ClassVar[str] = support.default_test_runtime()
    DEV: ClassVar[bool] = True
    PREFIX: ClassVar[str] = probes.CHANGED_SUBNET_PREFIX

    @classmethod
    def start_stack(cls) -> None:
        cls.stack.up()
        cls.stack.compose("down", "--remove-orphans", timeout=300, check=True)
        cls.stack.settings["SUBNET_PREFIX"] = cls.PREFIX
        cls.stack.up()

    def test_range_changed_containers_keep_no_trace_of_previous_range(self) -> None:
        for service in self.services:
            with self.subTest(service=service):
                details: dict[str, Any] = self.stack.inspect(service)
                configured: str = json.dumps(
                    [
                        details["Config"]["Env"],
                        details["HostConfig"]["ExtraHosts"],
                        details["NetworkSettings"]["Networks"],
                    ]
                )
                hosts: str = probes.execute_checked(
                    self.stack, service, ["cat", "/etc/hosts"]
                )

                self.assertNotIn(f"{probes.SUBNET_PREFIX}.", configured)
                self.assertNotIn(f"{probes.SUBNET_PREFIX}.", hosts)

    def test_range_changed_service_names_resolve_to_new_documented_addresses(self) -> None:
        pairs: dict[tuple[str, str], str] = probes.paths_for(probes.ALLOWED_PATHS, self.services)

        resolved: dict[tuple[str, str], str | None] = {
            (source, name): probes.resolve_in(self.stack, source, name)
            for source, name in pairs
        }

        self.assertEqual(
            resolved, {pair: self.address(suffix) for pair, suffix in pairs.items()}
        )
