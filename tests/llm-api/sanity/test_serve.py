from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPOSITORY

SCRIPT: Path = REPOSITORY / "services" / "llm-api" / "serve.sh"
RECORD: str = '#!/bin/sh\nprintf "%s\\n" "$@" > "$RECORD.args"\nenv > "$RECORD.env"\n'
UV_STUB: str = """#!/bin/sh
if [ "$1" = run ]; then
    printf "%s\n" "$@" > "$RECORD.uv"
    until [ "$1" = -- ]; do shift; done
    shift
    exec "$@"
fi
"""


class ServeScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        directory: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root: Path = Path(directory.name)
        self.record: Path = self.root / "record"
        self.script: Path = self.root / "services" / "llm-api" / "serve.sh"
        self.script.parent.mkdir(parents=True)
        shutil.copy2(SCRIPT, self.script)
        for path, text in ((self.root / "bin" / "uv", UV_STUB), (self.root / "venv" / "bin" / "python", RECORD)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)

    def run_script(self, *arguments: str, **extra: str) -> subprocess.CompletedProcess[str]:
        env: dict[str, str] = {
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "HOME": str(self.root),
            "LLM_API_VENV": str(self.root / "venv"), "RECORD": str(self.record), **extra,
        }
        return subprocess.run([str(self.script), *arguments], env=env, cwd=self.root, capture_output=True, text=True, timeout=30)

    def started(self) -> tuple[list[str], dict[str, str]]:
        lines: list[str] = Path(f"{self.record}.env").read_text().splitlines()
        return Path(f"{self.record}.args").read_text().splitlines(), dict(line.partition("=")[::2] for line in lines)

    def test_missing_unknown_and_extra_parameters_print_usage_and_start_nothing(self) -> None:
        for arguments in ((), ("staging",), ("",), ("DEV",), ("dev", "x")):
            result = self.run_script(*arguments)
            self.assertEqual((result.returncode, result.stdout), (2, ""), arguments)
            self.assertIn("{dev|integration|production}", result.stderr)
            self.assertFalse(Path(f"{self.record}.args").exists())

    def test_every_mode_has_security_flags_and_local_endpoints_without_credentials(self) -> None:
        for name, port, upstream in (("dev", "8010", "8000"), ("integration", "8011", "8001"), ("production", "8010", "8000")):
            with self.subTest(name=name):
                result = self.run_script(name)
                self.assertEqual(result.returncode, 0, result.stderr)
                arguments, env = self.started()
                for flag in ("--no-proxy-headers", "--no-server-header", "--no-access-log", "--limit-concurrency", "--timeout-graceful-shutdown"):
                    self.assertIn(flag, arguments)
                self.assertEqual(("--reload" in arguments), name == "dev")
                self.assertEqual(arguments[arguments.index("--port") + 1], port)
                self.assertEqual(arguments[arguments.index("--host") + 1], "127.0.0.1")
                self.assertGreater(int(arguments[arguments.index("--limit-concurrency") + 1]), 64)
                self.assertGreater(int(arguments[arguments.index("--timeout-graceful-shutdown") + 1]), 27)
                self.assertEqual(env["WEB_API_BASE_URL"], f"http://127.0.0.1:{upstream}")
                self.assertFalse(any(key.startswith(("AWS_", "BEDROCK_")) for key in env))

    def test_root_dotenv_is_passed_to_uv_and_explicit_web_api_origin_survives(self) -> None:
        (self.root / ".env").write_text("WEB_API_BASE_URL=http://dotenv.test\n")
        result = self.run_script("production", WEB_API_BASE_URL="http://shell.test", LLM_PROVIDER="keyword")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(f"{self.record}.uv").read_text().splitlines()[:4],
                         ["run", "--no-project", "--env-file", ".env"])
        _, env = self.started()
        self.assertEqual((env["WEB_API_BASE_URL"], env["LLM_PROVIDER"]), ("http://shell.test", "keyword"))
