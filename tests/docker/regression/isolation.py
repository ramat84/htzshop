from __future__ import annotations

import platform
import socket
import subprocess
import time
import unittest
from collections.abc import Sequence
from typing import Any, ClassVar, Final

import support
from regression import probes

NO_INTERNET: Final[str] = (
    "the test host cannot resolve and reach a public host on 443; "
    "the design verifies egress only with internet access"
)
ISOLATED_GATEWAY_OPTION: Final[str] = "com.docker.network.bridge.gateway_mode_ipv4"
REACHABLE_WITHIN: Final[float] = 5.0


def linux_engine_on_test_host() -> bool:
    if platform.system() != "Linux":
        return False
    result: subprocess.CompletedProcess[str] = support.run(
        ["docker", "info", "--format", "{{.OSType}}|{{.OperatingSystem}}"], check=True
    )
    system, _, name = result.stdout.strip().partition("|")
    return system == "linux" and "Docker Desktop" not in name


class IsolationScenarios(unittest.TestCase):
    RUNTIME: ClassVar[str]
    DEV: ClassVar[bool]
    PREFIX: ClassVar[str] = probes.SUBNET_PREFIX
    maxDiff = None
    stack: ClassVar[support.Stack]
    services: ClassVar[tuple[str, ...]]
    matrices: ClassVar[dict[int, probes.Reach]]

    @classmethod
    def setUpClass(cls) -> None:
        if cls.RUNTIME not in support.engine_runtimes():
            raise unittest.SkipTest(f"the engine does not list the runtime {cls.RUNTIME}")
        cls.services = support.DEV_SERVICES if cls.DEV else support.SERVICES
        cls.matrices = {}
        cls.stack = support.Stack(
            probes.PROJECT, probes.SUBNET_PREFIX, probes.WEB_PORT, runtime=cls.RUNTIME
        )
        cls.addClassCleanup(cls.stack.destroy)
        cls.start_stack()
        probes.start_listeners(cls.stack, cls.PREFIX, cls.services)

    @classmethod
    def start_stack(cls) -> None:
        cls.stack.up()

    @classmethod
    def matrix(cls, port: int) -> probes.Reach:
        if port not in cls.matrices:
            cls.matrices[port] = probes.probe_matrix(
                cls.stack, cls.PREFIX, cls.services, port
            )
        return cls.matrices[port]

    def address(self, suffix: str) -> str:
        return probes.address_of(self.PREFIX, suffix)

    def allowed_names(self) -> set[tuple[str, str]]:
        return set(probes.paths_for(probes.ALLOWED_PATHS, self.services))

    def addresses_on(self, paths: dict[tuple[str, str], str]) -> set[tuple[str, str]]:
        return {
            (source, self.address(suffix))
            for (source, _), suffix in probes.paths_for(paths, self.services).items()
        }

    def isolated_services(self) -> tuple[str, ...]:
        outbound: set[str] = {"web"} if self.DEV else {"web", "llm-api"}
        return tuple(service for service in self.services if service not in outbound)

    def public_target(self) -> probes.PublicTarget:
        target: probes.PublicTarget | None = probes.public_target()
        if target is None:
            self.skipTest(NO_INTERNET)
        return target

    def assert_reach(
        self, actual: frozenset[tuple[str, str]], expected: set[tuple[str, str]], subject: str
    ) -> None:
        self.assertEqual(
            sorted(actual),
            sorted(expected),
            f"{subject}: reachable but forbidden {sorted(actual - expected)}; "
            f"allowed but unreachable {sorted(expected - actual)}",
        )

    def test_runtime_started_stack_runs_every_container_under_selected_runtime(self) -> None:
        observed: dict[str, tuple[str, bool]] = {}
        for service in self.services:
            kernel: str = probes.execute_checked(self.stack, service, ["uname", "-r"])
            observed[service] = (
                str(self.stack.inspect(service)["HostConfig"]["Runtime"]),
                "gvisor" in kernel,
            )

        self.assertEqual(
            observed,
            {service: (self.RUNTIME, self.RUNTIME == "runsc") for service in self.services},
            "expected every container under the selected runtime",
        )

    def test_project_running_stack_has_exactly_the_services_of_its_mode(self) -> None:
        self.assertEqual(probes.project_services(), frozenset(self.services))

    def test_publication_running_stack_publishes_only_web_on_loopback(self) -> None:
        published: dict[str, list[str]] = {}
        bindings: dict[str, dict[str, Any]] = {}
        for service in self.services:
            identifier: str = self.stack.container_id(service)
            published[service] = support.run(
                ["docker", "port", identifier], check=True
            ).stdout.split("\n")[:-1]
            details: dict[str, Any] = self.stack.inspect(service)
            bindings[service] = details["HostConfig"]["PortBindings"] or {}

        self.assertEqual(
            published,
            {
                service: (
                    [f"8080/tcp -> {probes.LOOPBACK}:{probes.WEB_PORT}"]
                    if service == "web"
                    else []
                )
                for service in self.services
            },
        )
        self.assertEqual(
            bindings,
            {
                service: (
                    {
                        "8080/tcp": [
                            {"HostIp": probes.LOOPBACK, "HostPort": str(probes.WEB_PORT)}
                        ]
                    }
                    if service == "web"
                    else {}
                )
                for service in self.services
            },
        )

    @unittest.skipUnless(linux_engine_on_test_host(), "needs a Linux engine on the test host")
    def test_publication_web_port_listens_on_no_host_address_but_loopback(self) -> None:
        table: str = ""
        for source in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                with open(source, encoding="ascii") as handle:
                    table += handle.read()
            except FileNotFoundError:
                continue

        addresses: frozenset[str] = probes.listening_addresses(table, probes.WEB_PORT)

        self.assertLessEqual(
            addresses,
            {probes.LOOPBACK},
            f"expected port {probes.WEB_PORT} on loopback only, found {sorted(addresses)}",
        )

    def test_networks_running_stack_match_documented_isolation(self) -> None:
        networks: set[str] = {
            network for service in self.services for network in probes.ENDPOINTS[service]
        }
        observed: dict[str, tuple[str, bool, str, bool]] = {}
        expected: dict[str, tuple[str, bool, str, bool]] = {}
        for network in sorted(networks):
            details: dict[str, Any] = probes.inspect_network(self.stack, network)
            observed[network] = (
                details["IPAM"]["Config"][0]["Subnet"],
                details["Internal"],
                (details["Options"] or {}).get(ISOLATED_GATEWAY_OPTION, "nat"),
                details["EnableIPv6"],
            )
            isolated: bool = network != "edge" and (network != "llm_upstream" or self.DEV)
            expected[network] = (
                f"{self.PREFIX}.{probes.NETWORK_OCTETS[network]}.0/24",
                isolated,
                "isolated" if isolated else "nat",
                False,
            )

        self.assertEqual(observed, expected)

    def test_addresses_running_stack_match_documented_addresses_and_macs(self) -> None:
        self.assertEqual(
            probes.endpoint_snapshot(self.stack, self.services),
            probes.documented_endpoints(self.PREFIX, self.services),
        )

    def test_listen_setting_running_containers_receive_documented_addresses(self) -> None:
        observed: dict[str, list[str]] = {}
        for service in probes.LISTEN_SUFFIXES:
            environment: list[str] = self.stack.inspect(service)["Config"]["Env"]
            values: list[str] = [
                entry.partition("=")[2]
                for entry in environment
                if entry.startswith("LISTEN_ADDRESSES=")
            ]
            observed[service] = values[0].split() if values else []

        self.assertEqual(
            observed,
            {
                service: list(probes.listen_addresses(self.PREFIX, service))
                for service in probes.LISTEN_SUFFIXES
            },
        )

    def test_listen_service_ports_are_bound_only_to_documented_addresses(self) -> None:
        for service, port in probes.SERVICE_PORTS.items():
            with self.subTest(service=service):
                table: str = probes.execute_checked(
                    self.stack,
                    service,
                    ["sh", "-c", "cat /proc/net/tcp; cat /proc/net/tcp6 2>/dev/null || true"],
                )
                addresses: frozenset[str] = probes.listening_addresses(table, port)

                self.assertLessEqual(
                    addresses,
                    set(probes.listen_addresses(self.PREFIX, service)),
                    f"{service} port {port} listens on {sorted(addresses)}",
                )
                if service == "web":
                    self.assertEqual(
                        addresses, {self.address("1.10")}, "expected nginx to listen"
                    )

    def test_probe_listeners_answer_inside_destination_only_where_bound(self) -> None:
        for service in probes.LISTEN_SUFFIXES:
            with self.subTest(service=service):
                own: tuple[str, ...] = probes.addresses_of(self.PREFIX, service)

                connected: frozenset[str] = probes.probe_from(
                    self.stack, service, own, probes.BOUND_PORT
                )

                self.assertEqual(
                    connected,
                    set(probes.listen_addresses(self.PREFIX, service)),
                    f"the temporary listeners of {service} are not bound as documented",
                )

    @unittest.skipUnless(linux_engine_on_test_host(), "needs a Linux engine on the test host")
    def test_host_listeners_on_documented_addresses_reached_only_on_web_edge(self) -> None:
        reach: probes.Reach = probes.probe_from_host(
            self.stack, self.PREFIX, self.services, probes.BOUND_PORT
        )
        expected: set[tuple[str, str]] = {(probes.HOST_SOURCE, self.address("1.10"))}

        self.assert_reach(reach.tcp, expected, "host over TCP")
        self.assert_reach(reach.udp, expected, "host over UDP")

    @unittest.skipUnless(linux_engine_on_test_host(), "needs a Linux engine on the test host")
    def test_host_listeners_on_all_addresses_reached_only_on_documented_exceptions(
        self,
    ) -> None:
        reach: probes.Reach = probes.probe_from_host(
            self.stack, self.PREFIX, self.services, probes.ANY_PORT
        )
        exceptions: tuple[str, ...] = ("1.10",) if self.DEV else ("1.10", "7.11")
        expected: set[tuple[str, str]] = {
            (probes.HOST_SOURCE, self.address(suffix)) for suffix in exceptions
        }

        self.assert_reach(reach.tcp, expected, "host over TCP")
        self.assert_reach(reach.udp, expected, "host over UDP")

    def test_matrix_documented_listeners_by_name_connect_exactly_allowed_pairs(self) -> None:
        reach: probes.Reach = self.matrix(probes.BOUND_PORT)
        actual: frozenset[tuple[str, str]] = frozenset(
            (source, host) for source, host in reach.tcp if host in self.services
        )

        self.assert_reach(actual, self.allowed_names(), "TCP by name")

    def test_matrix_documented_listeners_by_address_connect_exactly_allowed_paths(
        self,
    ) -> None:
        reach: probes.Reach = self.matrix(probes.BOUND_PORT)
        actual: frozenset[tuple[str, str]] = frozenset(
            (source, host) for source, host in reach.tcp if host not in self.services
        )

        self.assert_reach(actual, self.addresses_on(probes.ALLOWED_PATHS), "TCP by address")

    def test_matrix_documented_listeners_receive_datagrams_only_on_allowed_paths(
        self,
    ) -> None:
        reach: probes.Reach = self.matrix(probes.BOUND_PORT)
        expected: set[tuple[str, str]] = self.allowed_names() | self.addresses_on(
            probes.ALLOWED_PATHS
        )

        self.assert_reach(reach.udp, expected, "UDP by name and address")

    def test_limit_listeners_on_all_addresses_by_address_add_only_documented_reverse(
        self,
    ) -> None:
        reach: probes.Reach = self.matrix(probes.ANY_PORT)
        expected: set[tuple[str, str]] = self.addresses_on(
            probes.ALLOWED_PATHS
        ) | self.addresses_on(probes.DOCUMENTED_REVERSE_PATHS)

        for protocol, pairs in (("TCP", reach.tcp), ("UDP", reach.udp)):
            with self.subTest(protocol=protocol):
                actual: frozenset[tuple[str, str]] = frozenset(
                    (source, host) for source, host in pairs if host not in self.services
                )
                self.assert_reach(actual, expected, f"{protocol} by address")

    def test_limit_listeners_on_all_addresses_by_name_match_documented_limit_of_runtime(
        self,
    ) -> None:
        reach: probes.Reach = self.matrix(probes.ANY_PORT)
        expected: set[tuple[str, str]] = self.allowed_names()
        if self.RUNTIME == "runc":
            expected |= set(probes.paths_for(probes.DOCUMENTED_REVERSE_PATHS, self.services))

        for protocol, pairs in (("TCP", reach.tcp), ("UDP", reach.udp)):
            with self.subTest(protocol=protocol):
                actual: frozenset[tuple[str, str]] = frozenset(
                    (source, host) for source, host in pairs if host in self.services
                )
                self.assert_reach(
                    actual,
                    expected,
                    f"{protocol} by name under {self.RUNTIME} (documented accepted limit)",
                )

    def test_egress_containers_with_outbound_path_connect_public_address(self) -> None:
        target: probes.PublicTarget = self.public_target()
        outbound: list[str] = [
            service for service in self.services if service not in self.isolated_services()
        ]

        connected: dict[str, bool] = {
            service: bool(probes.probe_from(self.stack, service, (target.address,), 443))
            for service in outbound
        }

        self.assertEqual(connected, dict.fromkeys(outbound, True))

    def test_egress_isolated_containers_cannot_connect_public_address(self) -> None:
        target: probes.PublicTarget = self.public_target()
        control: frozenset[str] = probes.probe_from(self.stack, "web", (target.address,), 443)
        self.assertEqual(control, {target.address}, "positive control from web failed")

        connected: dict[str, bool] = {
            service: bool(probes.probe_from(self.stack, service, (target.address,), 443))
            for service in self.isolated_services()
        }

        self.assertEqual(connected, dict.fromkeys(self.isolated_services(), False))

    def test_egress_isolated_containers_cannot_resolve_public_name(self) -> None:
        target: probes.PublicTarget = self.public_target()
        for service in self.isolated_services():
            self.assertIsNotNone(
                probes.resolve_in(self.stack, service, "localhost"),
                f"positive control: the resolution probe fails in {service}",
            )

        resolved: dict[str, str | None] = {
            service: probes.resolve_in(self.stack, service, target.name)
            for service in self.isolated_services()
        }

        self.assertEqual(resolved, dict.fromkeys(self.isolated_services()))

    def test_egress_isolated_containers_cannot_reach_host_addresses(self) -> None:
        target: probes.PublicTarget = self.public_target()
        primary: str = probes.host_address(target.address)
        sources: Sequence[str] = self.isolated_services()
        with socket.create_server((probes.ANY_ADDRESS, 0), backlog=128) as server:
            port: int = server.getsockname()[1]
            if not probes.probe_from(self.stack, "web", (primary,), port):
                self.skipTest(
                    "the host refuses connections from containers, so this probe "
                    "cannot be shown to succeed from anywhere"
                )

            connected: dict[str, list[str]] = {}
            for service in sources:
                gateways: list[str] = [
                    self.address(f"{probes.NETWORK_OCTETS[network]}.1")
                    for network in probes.ENDPOINTS[service]
                ]
                connected[service] = sorted(
                    probes.probe_from(self.stack, service, (primary, *gateways), port)
                )

        self.assertEqual(connected, {service: [] for service in sources})


class DevIsolationScenarios(IsolationScenarios):
    DEV: ClassVar[bool] = True

    def restore_db_listeners(self) -> None:
        probes.start_listeners(self.stack, self.PREFIX, ("db",))

    def start_recreation_listener(self) -> None:
        probes.start_listener(
            self.stack, "db", probes.RECREATION_PORT, (probes.ANY_ADDRESS,)
        )

    def stop_recreation_listener(self) -> None:
        port: int = probes.RECREATION_PORT
        self.stack.execute(
            "db",
            "sh",
            "-c",
            f'kill "$(cat /tmp/htzt-{port}.pid)"; rm -f /tmp/htzt-{port}.pid',
        )

    def assert_reconnects_after_db_recreation(self, source: str) -> None:
        self.start_recreation_listener()
        self.addCleanup(self.stop_recreation_listener)
        self.assertEqual(
            probes.probe_from(self.stack, source, ("db",), probes.RECREATION_PORT),
            {"db"},
            f"expected {source} to reach db before the re-creation",
        )
        before: str = self.stack.container_id("db")
        self.addCleanup(self.restore_db_listeners)

        self.stack.compose(
            "up", "--detach", "--force-recreate", "--wait", "db", timeout=300, check=True
        )
        self.start_recreation_listener()
        started: float = time.monotonic()
        elapsed: float = float("inf")
        while time.monotonic() - started < REACHABLE_WITHIN * 3:
            if probes.probe_from(self.stack, source, ("db",), probes.RECREATION_PORT):
                elapsed = time.monotonic() - started
                break
            time.sleep(0.2)

        self.assertNotEqual(self.stack.container_id("db"), before, "db was not re-created")
        self.assertLessEqual(
            elapsed,
            REACHABLE_WITHIN,
            f"{source} reached the re-created db after {elapsed:.1f} s",
        )

    def test_recreation_db_reachable_from_web_by_name_within_five_seconds(self) -> None:
        self.assert_reconnects_after_db_recreation("web")

    def test_recreation_db_reachable_from_website_api_by_name_within_five_seconds(
        self,
    ) -> None:
        self.assert_reconnects_after_db_recreation("website-api")
