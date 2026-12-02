from __future__ import annotations

import unittest
import uuid

import support


class RuntimeImagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        cls.stack = support.Stack(f"htzt-images-{uuid.uuid4().hex[:8]}", "10.246", 18246, dev=False)
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.up()

    def test_each_image_contains_actual_runtime_files(self) -> None:
        paths = {
            "db": ("/srv/app/migration/products.sql", "/srv/app/scripts/csv_importer_client.sh"),
            "website-api": ("/srv/app/product_api/app.py",),
            "llm-api": ("/srv/app/llm_api/app.py",),
            "web": ("/srv/app/index.php", "/srv/app/public/assets/app.js"),
        }
        for name, files in paths.items():
            for file in files:
                with self.subTest(service=name, file=file):
                    result = self.stack.execute(name, "test", "-r", file)
                    self.assertEqual(0, result.returncode, result.stderr)

    def test_secret_is_absent_from_service_logs_arguments_and_image_history(self) -> None:
        secret = self.stack.secret
        self.assertTrue(secret)
        for name in self.stack.services:
            with self.subTest(service=name):
                details = self.stack.inspect(name)
                image = details["Config"]["Image"]
                for result in (
                    self.stack.compose("logs", "--no-color", name, check=True),
                    support.run(["docker", "top", self.stack.container_id(name), "-eo", "pid,args"], check=True),
                    support.run(["docker", "image", "history", "--no-trunc", image], check=True),
                ):
                    self.assertFalse(secret in result.stdout + result.stderr, f"credential present for {name}")
                self.assertFalse(any(secret in item for item in details["Config"]["Env"]))

    def test_runtime_images_exclude_checkout_secrets_catalogs_and_fixtures(self) -> None:
        for name in self.stack.services:
            with self.subTest(service=name):
                result = self.stack.execute(name, "sh", "-c",
                    "test ! -e /srv/app/.env && test ! -e /srv/app/secrets "
                    "&& test ! -e /srv/app/migration/catalog_no_prices.csv "
                    "&& test ! -e /srv/app/scripts/csv_importer.py "
                    "&& test ! -e /srv/app/product_api/fixture.py")
                self.assertEqual(0, result.returncode, result.stderr)

    def test_images_use_pinned_runtime_versions(self) -> None:
        cases = {
            "web": (("php", "-v"), "PHP 8.5.13"),
            "website-api": (("python", "--version"), "Python 3.14.10"),
            "llm-api": (("python", "--version"), "Python 3.14.10"),
            "db": (("mariadbd", "--version"), "13.1.2-MariaDB"),
        }
        for service, (command, version) in cases.items():
            with self.subTest(service=service):
                result = self.stack.execute(service, *command)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn(version, result.stdout)

    def test_nginx_and_php_fpm_check_running_configuration(self) -> None:
        for command in (
            ("nginx", "-t", "-c", "/tmp/nginx.conf"),
            ("php-fpm", "-t", "--fpm-config", "/etc/web/php-fpm.conf"),
        ):
            with self.subTest(command=command):
                result = self.stack.execute("web", *command)
                self.assertEqual(0, result.returncode, result.stderr)
