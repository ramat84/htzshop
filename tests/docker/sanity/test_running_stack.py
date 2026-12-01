from __future__ import annotations

import json
import unittest
import uuid
from urllib.request import urlopen

import support

USERS = {"web": "82:82", "website-api": "10001:10001", "llm-api": "10001:10001"}
MEMORY_BYTES = 1024 * 1024


class RunningStackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        cls.stack = support.Stack(f"htzt-sanity-{uuid.uuid4().hex[:8]}", "10.242", 18242, dev=False)
        cls.addClassCleanup(cls.stack.destroy)
        (cls.stack.secrets_directory / "db_root_password").unlink()
        cls.stack.up()
        cls.services = {name: cls.stack.inspect(name) for name in cls.stack.services}

    def test_four_applications_are_healthy_without_configured_credentials(self) -> None:
        active = self.stack.compose("ps", "--services", "--status", "running", check=True)
        self.assertEqual(set(support.SERVICES), set(active.stdout.splitlines()))
        for name, details in self.services.items():
            with self.subTest(service=name):
                self.assertEqual("healthy", details["State"]["Health"]["Status"])
                self.assertEqual(0, details["RestartCount"])
                self.assertNotEqual("runsc", details["HostConfig"]["Runtime"])

    def test_shop_home_is_public_and_internal_services_do_not_publish_ports(self) -> None:
        for name, details in self.services.items():
            with self.subTest(service=name):
                bindings = details["HostConfig"]["PortBindings"]
                self.assertEqual(
                    {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18242"}]} if name == "web" else {},
                    bindings or {},
                )
        with urlopen("http://127.0.0.1:18242/", timeout=5) as response:
            self.assertEqual(200, response.status)
            self.assertIn(b'dir="rtl"', response.read())

    def test_containers_run_with_bounded_resources_and_hardened_settings(self) -> None:
        for name, details in self.services.items():
            with self.subTest(service=name):
                host = details["HostConfig"]
                self.assertTrue(host["ReadonlyRootfs"])
                self.assertFalse(host["Privileged"])
                for setting in ("PidMode", "IpcMode", "UTSMode", "NetworkMode"):
                    self.assertNotEqual("host", host[setting])
                self.assertIn("no-new-privileges:true", host["SecurityOpt"])
                self.assertEqual({"ALL"}, set(host["CapDrop"]))
                expected_caps = {"CAP_DAC_OVERRIDE", "CAP_CHOWN", "CAP_SETGID", "CAP_SETUID"} if name == "db" else set()
                self.assertEqual(expected_caps, {
                    cap if cap.startswith("CAP_") else f"CAP_{cap}" for cap in host["CapAdd"] or []
                })
                self.assertEqual("unless-stopped", host["RestartPolicy"]["Name"])
                self.assertEqual((768 if name == "db" else 256) * MEMORY_BYTES, host["Memory"])
                self.assertEqual(1_000_000_000, host["NanoCpus"])
                self.assertEqual(1024 if name == "db" else 512, host["PidsLimit"])
                if name in USERS:
                    self.assertEqual(USERS[name], details["Config"]["User"])

    def test_database_server_drops_bootstrap_privileges(self) -> None:
        result = self.stack.execute("db", "sh", "-c", 'cat "/proc/$(pidof mariadbd)/status"')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertRegex(result.stdout, r"(?m)^Uid:\s+999\s+999\s+999\s+999$")
        self.assertRegex(result.stdout, r"(?m)^CapEff:\s+0+$")

    def test_read_only_root_and_no_host_engine_socket(self) -> None:
        for name, details in self.services.items():
            with self.subTest(service=name):
                mounts = {mount["Destination"] for mount in details["Mounts"]}
                self.assertFalse(any(path.endswith("docker.sock") for path in mounts))
                attempt = self.stack.execute(name, "sh", "-c", ": > /etc/htzt-test-probe")
                self.assertNotEqual(0, attempt.returncode)

    def test_only_database_and_product_api_mount_reader_credentials(self) -> None:
        mounts = {
            name: mount for name, details in self.services.items()
            for mount in details["Mounts"] if mount["Destination"] == "/run/htzshop-db-reader"
        }
        self.assertEqual({"db", "website-api"}, set(mounts))
        self.assertFalse(mounts["website-api"]["RW"])
        metadata = self.stack.execute("website-api", "stat", "-c", "%a %u %g", "/run/htzshop-db-reader/password")
        self.assertEqual(0, metadata.returncode, metadata.stderr)
        self.assertEqual("640 999 999", metadata.stdout.strip())

    def test_database_storage_survives_recreation(self) -> None:
        before = {mount["Name"] for mount in self.services["db"]["Mounts"] if mount["Type"] == "volume"}
        self.stack.compose("up", "--no-build", "--wait", "--force-recreate", check=True, timeout=150)
        after = json.loads(self.stack.compose("ps", "--format", "json", "db", check=True).stdout)
        self.assertEqual("healthy", after["Health"])
        current = self.stack.inspect("db")
        self.assertEqual(before, {mount["Name"] for mount in current["Mounts"] if mount["Type"] == "volume"})
