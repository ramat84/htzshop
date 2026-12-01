from __future__ import annotations

import json
import unittest
import uuid

import support

SERVICE_PORTS = {"web": 8080, "llm-api": 8000, "website-api": 8080, "db": 3306}
SERVICE_ADDRESS_SUFFIXES = {"web": "1.10", "llm-api": "2.11", "website-api": "5.12", "db": "6.13"}
REACHABLE = {"web": {"llm-api"}, "llm-api": {"website-api"}, "website-api": {"db"}, "db": set()}
NETWORK_ENDPOINTS = {
    "edge": {"web": ("1.10", "01:10")},
    "web_llm": {"web": ("2.10", "02:10"), "llm-api": ("2.11", "02:11")},
    "llm_api": {"llm-api": ("5.11", "05:11"), "website-api": ("5.12", "05:12")},
    "api_db": {"website-api": ("6.12", "06:12"), "db": ("6.13", "06:13")},
    "llm_upstream": {"llm-api": ("7.11", "07:11")},
}
PYTHON_PROBE = (
    "import socket, sys\n"
    "with socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=0.8):\n"
    "    pass\n"
)
PHP_PROBE = (
    '$stream = @stream_socket_client("tcp://" . $argv[1] . ":" . $argv[2], '
    '$errno, $error, 0.8); exit($stream === false ? 1 : 0);'
)


def connects(stack: support.Stack, source: str, address: str, port: int) -> bool:
    command = ("php", "-r", PHP_PROBE) if source == "web" else ("python3", "-c", PYTHON_PROBE)
    result = stack.execute(source, *command, address, str(port), timeout=10)
    if result.returncode not in (0, 1):
        raise AssertionError(f"socket probe failed to execute for {source}: {result.stderr}")
    return result.returncode == 0


def assert_network_endpoints(test: unittest.TestCase, stack: support.Stack, prefix: str) -> None:
    for network, peers in NETWORK_ENDPOINTS.items():
        network_name = f"{stack.project}_{network}"
        result = support.run(["docker", "network", "inspect", network_name], check=True)
        info = json.loads(result.stdout)[0]
        expected_internal = network in {"web_llm", "llm_api", "api_db"} or (
            network == "llm_upstream" and stack.dev
        )
        test.assertEqual(expected_internal, info["Internal"], network_name)
        ids = {stack.container_id(peer): peer for peer in peers}
        test.assertEqual(set(ids), set(info["Containers"]), network_name)
        for identifier, endpoint in info["Containers"].items():
            address, mac = peers[ids[identifier]]
            test.assertEqual(f"{prefix}.{address}/24", endpoint["IPv4Address"])
            test.assertEqual(f"02:00:00:00:{mac}", endpoint["MacAddress"])


class IsolationScenarios:
    runtime = "runc"
    dev = False
    prefix = "10.247"
    port = 18247

    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        if cls.runtime != "runc" and cls.runtime not in support.engine_runtimes():
            raise unittest.SkipTest(f"Docker Engine has no {cls.runtime} runtime")
        cls.stack = support.Stack(
            f"htzt-isolated-{uuid.uuid4().hex[:8]}", cls.prefix, cls.port,
            dev=cls.dev, runtime=cls.runtime,
        )
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.up()

    def test_services_use_expected_runtime_and_no_unexpected_network(self) -> None:
        for name in self.stack.services:
            with self.subTest(service=name):
                self.assertEqual(self.runtime, self.stack.inspect(name)["HostConfig"]["Runtime"])
        assert_network_endpoints(self, self.stack, self.prefix)

    def test_only_the_intended_caller_can_connect_to_each_internal_listener_by_name(self) -> None:
        for source in self.stack.services:
            for destination, port in SERVICE_PORTS.items():
                if source != destination:
                    with self.subTest(source=source, destination=destination):
                        self.assertEqual(destination in REACHABLE[source],
                                         connects(self.stack, source, destination, port))

    def test_only_the_intended_caller_can_connect_to_each_internal_listener_by_address(self) -> None:
        for source in self.stack.services:
            for destination, port in SERVICE_PORTS.items():
                if source != destination:
                    with self.subTest(source=source, destination=destination):
                        address = f"{self.prefix}.{SERVICE_ADDRESS_SUFFIXES[destination]}"
                        self.assertEqual(destination in REACHABLE[source],
                                         connects(self.stack, source, address, port))
