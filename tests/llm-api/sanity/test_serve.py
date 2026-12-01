from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPOSITORY

SCRIPT: Path = REPOSITORY / "services" / "llm-api" / "serve.sh"
CLOUD: dict[str, str] = {
    "AWS_REGION": "eu-west-1", "BEDROCK_MODEL_ID": "m", "WEB_API_BASE_URL": "http://w:1", "LLM_API_ALLOWED_HOSTS": "h",
}
RECORD: str = '#!/bin/sh\nprintf "%s\\n" "$@" > "$RECORD.args"\nenv > "$RECORD.env"\n'


class ServeScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        directory: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root: Path = Path(directory.name)
        self.record: Path = self.root / "record"
        for path, text in ((self.root / "bin" / "uv", "#!/bin/sh\nexit 0\n"), (self.root / "venv" / "bin" / "python", RECORD)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)

    def run_script(self, *arguments: str, **extra: str) -> subprocess.CompletedProcess[str]:
        env: dict[str, str] = {
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "HOME": str(self.root),
            "LLM_API_VENV": str(self.root / "venv"), "RECORD": str(self.record), **extra,
        }
        return subprocess.run([str(SCRIPT), *arguments], env=env, cwd=self.root, capture_output=True, text=True, timeout=30)

    def started(self) -> tuple[list[str], dict[str, str]]:
        lines: list[str] = Path(f"{self.record}.env").read_text().splitlines()
        return Path(f"{self.record}.args").read_text().splitlines(), dict(line.partition("=")[::2] for line in lines)

    def test_missing_unknown_and_extra_parameters_print_usage_and_start_nothing(self) -> None:
        for arguments in ((), ("staging",), ("",), ("DEV",), ("dev", "x")):
            result = self.run_script(*arguments)
            self.assertEqual((result.returncode, result.stdout), (2, ""), arguments)
            self.assertIn("{dev|integration|production}", result.stderr)
            self.assertFalse(Path(f"{self.record}.args").exists())

    def test_every_environment_starts_with_the_security_flags(self) -> None:
        for name in ("dev", "integration", "production"):
            self.assertEqual(self.run_script(name, **CLOUD).returncode, 0, name)
            arguments, _ = self.started()
            for flag in ("--no-proxy-headers", "--no-server-header", "--no-access-log", "--limit-concurrency", "--timeout-graceful-shutdown"):
                self.assertIn(flag, arguments, name)
            self.assertEqual(("--reload" in arguments), name == "dev")
            self.assertEqual(arguments[arguments.index("--port") + 1], "8011" if name == "integration" else "8010")
            self.assertEqual(arguments[arguments.index("--host") + 1], "127.0.0.1")

    def test_dev_never_passes_real_credentials_and_uses_local_endpoints(self) -> None:
        real: dict[str, str] = {"AWS_ACCESS_KEY_ID": "real", "AWS_SECRET_ACCESS_KEY": "real", "AWS_SESSION_TOKEN": "real", "AWS_PROFILE": "real"}
        self.assertEqual(self.run_script("dev", **real).returncode, 0)
        _, env = self.started()
        self.assertEqual((env["AWS_ACCESS_KEY_ID"], env["AWS_SECRET_ACCESS_KEY"], env["AWS_CONFIG_FILE"]), ("test", "test", "/dev/null"))
        self.assertNotIn("real", env.values())
        self.assertEqual((env["AWS_ENDPOINT_URL_BEDROCK_RUNTIME"], env["WEB_API_BASE_URL"]), ("http://127.0.0.1:4566", "http://127.0.0.1:8000"))

    def test_cloud_environments_name_each_missing_setting(self) -> None:
        required: dict[str, tuple[str, ...]] = {"integration": ("AWS_REGION", "BEDROCK_MODEL_ID"), "production": tuple(CLOUD)}
        for name, settings in required.items():
            for setting in settings:
                result = self.run_script(name, **{key: value for key, value in CLOUD.items() if key != setting})
                self.assertEqual((result.returncode, setting in result.stderr), (1, True), (name, setting))

    def test_production_ignores_an_emulator_endpoint(self) -> None:
        self.run_script("production", **CLOUD, AWS_ENDPOINT_URL_BEDROCK_RUNTIME="http://127.0.0.1:4566")
        self.assertNotIn("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", self.started()[1])
