from __future__ import annotations

import unittest
import uuid

import support
from regression.isolation import assert_network_endpoints, connects


class FixedAddressTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        cls.prefix = "10.251"
        cls.stack = support.Stack(f"htzt-address-{uuid.uuid4().hex[:8]}", cls.prefix, 18251)
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.up()

    def test_first_start_uses_documented_addresses_and_macs(self) -> None:
        assert_network_endpoints(self, self.stack, self.prefix)

    def test_force_recreate_preserves_addresses_and_db_service_discovery(self) -> None:
        previous = self.stack.container_id("db")
        self.stack.compose("up", "--wait", "--no-build", "--force-recreate", check=True, timeout=150)
        self.assertNotEqual(previous, self.stack.container_id("db"))
        assert_network_endpoints(self, self.stack, self.prefix)
        self.assertTrue(connects(self.stack, "website-api", "db", 3306))
