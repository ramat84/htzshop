from __future__ import annotations

import socket
import unittest

from regression.isolation import IsolationScenarios, SERVICE_ADDRESS_SUFFIXES, SERVICE_PORTS


class StandardIsolationTest(IsolationScenarios, unittest.TestCase):
    def test_internal_container_addresses_do_not_accept_host_connections(self) -> None:
        for destination in ("llm-api", "website-api", "db"):
            port = SERVICE_PORTS[destination]
            address = f"{self.prefix}.{SERVICE_ADDRESS_SUFFIXES[destination]}"
            with self.subTest(destination=destination), self.assertRaises(OSError):
                with socket.create_connection((address, port), timeout=0.8):
                    pass


class RunscIsolationTest(IsolationScenarios, unittest.TestCase):
    runtime = "runsc"
    prefix = "10.250"
    port = 18250

    def test_resolver_override_is_read_only(self) -> None:
        mounts = self.stack.inspect("llm-api")["Mounts"]
        matches = [mount for mount in mounts if mount["Destination"] == "/etc/resolv.conf"]
        self.assertEqual(1, len(matches))
        self.assertFalse(matches[0]["RW"])
