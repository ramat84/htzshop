from __future__ import annotations

import unittest
import uuid
from urllib.request import urlopen

import support


class StartFailureTests(unittest.TestCase):
    def setUp(self) -> None:
        support.require_engine()
        self.stack = support.Stack(f"htzt-startfail-{uuid.uuid4().hex[:8]}", "10.243", 18243, dev=False)
        self.addCleanup(self.stack.destroy)

    def test_malformed_manual_import_leaves_shop_available_and_can_be_retried(self) -> None:
        catalog = self.stack.secrets_directory / "products.csv"
        valid_rows = (
            "id,name,description,image_url,price\n"
            "99101,Manual Catalog Probe,Integration test,https://example.com/manual-catalog.png,39\n"
        )
        catalog.write_text(valid_rows + "99102,Malformed row\n", encoding="utf-8")
        self.stack.compose("up", "--no-build", "--wait", timeout=150, check=True)

        url = "http://127.0.0.1:18243/search/manual%20catalog"
        self.assert_product_visible(url, False)
        command = ["./scripts/csv_importer.sh", str(catalog)]
        environment = support.clean_environment(self.stack.settings)
        rejected = support.run(command, environment=environment, timeout=40)
        self.assertNotEqual(0, rejected.returncode, rejected.stdout)
        self.assertIn("expected 5 fields", rejected.stderr)
        self.assert_product_visible(url, False)

        catalog.write_text(valid_rows, encoding="utf-8")
        support.run(command, environment=environment, timeout=40, check=True)
        self.assert_product_visible(url, True)

    def assert_product_visible(self, url: str, expected: bool) -> None:
        with urlopen(url, timeout=8) as response:
            self.assertEqual(200, response.status)
            self.assertEqual(expected, b"manual-catalog.png" in response.read())

    def test_explicit_empty_root_credential_blocks_startup_and_names_it(self) -> None:
        legacy_secret = self.stack.secrets_directory / "db_root_password"
        legacy_secret.chmod(0o600)
        legacy_secret.write_text("", encoding="ascii")
        result = self.stack.compose("up", "--no-build", "--wait", "--wait-timeout", "15", timeout=45)
        self.assertNotEqual(0, result.returncode, result.stdout)
        logs = self.stack.compose("logs", "--no-color", "db", check=True).stdout
        self.assertIn("root credential is empty", logs)
        running = self.stack.compose("ps", "--services", "--status", "running", check=True)
        self.assertNotIn("web", running.stdout.splitlines())
