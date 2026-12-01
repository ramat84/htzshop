import tempfile
import unittest
from pathlib import Path

from product_api.settings import load_settings


class DatabaseSettingsTests(unittest.TestCase):
    def test_defaults_are_loopback_and_use_read_only_account(self) -> None:
        settings = load_settings({})
        self.assertEqual((settings.host, settings.port, settings.user), (
            "127.0.0.1", 3306, "htzshop_reader",
        ))

    def test_explicit_password_wins_and_file_accepts_trailing_newline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            password_file = Path(directory) / "test-password"
            password_file.write_text("mock-file-password\n", encoding="utf-8")
            base: dict[str, str] = {"DB_PASSWORD_FILE": str(password_file)}
            self.assertEqual(load_settings(base).password, "mock-file-password")
            self.assertEqual(
                load_settings(base | {"DB_PASSWORD": "mock-explicit"}).password, "mock-explicit"
            )
            self.assertNotIn("mock-file-password", repr(load_settings(base)))

    def test_malformed_values_print_only_the_key(self) -> None:
        for key, value in (
            ("DB_HOST", "https://canary.test"),
            ("DB_PORT", "65536"),
            ("DB_USER", "canary\n"),
            ("DB_PASSWORD", "canary\x00"),
            ("DB_PASSWORD_FILE", "/nonexistent/test-password-file-canary"),
        ):
            with self.subTest(setting=key), self.assertRaises(ValueError) as caught:
                load_settings({key: value})
            self.assertEqual(str(caught.exception), key)
