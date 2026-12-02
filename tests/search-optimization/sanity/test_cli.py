import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

COMMAND = [str(ROOT / "scripts/optimize.sh")]


class CommandTests(unittest.TestCase):
    def test_unexpected_argument_exits_with_usage(self) -> None:
        result = subprocess.run(
            [*COMMAND, "unexpected"], capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("usage:", result.stderr)

    def test_parallel_rejects_missing_and_invalid_counts(self) -> None:
        for value in ((), ("0",), ("-1",), ("many",)):
            with self.subTest(value=value):
                result = self.run_in_temporary_checkout(None, "--parallel", *value)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("--parallel", result.stderr)

    def test_missing_provider_settings_exits_before_database_access(self) -> None:
        result = self.run_in_temporary_checkout()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("OPENAI_COMPATIBLE_BASE_URL", result.stderr)

    def test_loads_root_dotenv_and_honors_http_opt_in(self) -> None:
        result = self.run_in_temporary_checkout(
            "OPENAI_COMPATIBLE_BASE_URL='http://provider.invalid/v1'\n"
            "LLM_FORCE_HTTP=true\n",
            "--parallel", "3",
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("OPENAI_COMPATIBLE_MODEL", result.stderr)

    def test_exported_provider_url_overrides_dotenv(self) -> None:
        result = self.run_in_temporary_checkout(
            "OPENAI_COMPATIBLE_BASE_URL=https://provider.invalid/v1\n",
            OPENAI_COMPATIBLE_BASE_URL="invalid",
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("OPENAI_COMPATIBLE_BASE_URL", result.stderr)

    def run_in_temporary_checkout(
        self, dotenv: str | None = None, *args: str, **overrides: str,
    ) -> subprocess.CompletedProcess[str]:
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith(("OPENAI_COMPATIBLE_", "UV_ENV_FILE"))
            and name != "LLM_FORCE_HTTP"
        }
        environment.update(UV_NO_CACHE="true", **overrides)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            for filename in ("optimize.sh", "optimize.py", "optimize_db.py"):
                shutil.copy2(ROOT / "scripts" / filename, scripts)
            if dotenv is not None:
                (root / ".env").write_text(dotenv, encoding="utf-8")
            return subprocess.run(
                [str(scripts / "optimize.sh"), *args], cwd=scripts, env=environment,
                capture_output=True, text=True, timeout=5,
            )
