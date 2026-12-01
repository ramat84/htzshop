from __future__ import annotations

import importlib.metadata
import json
import shlex
import os
import re
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Final
from unittest import mock

from llm_api.main import create
from llm_api.messages import Outcome
from llm_api.settings import Settings, load_settings
from sanity.documents import (
    DocumentedService,
    Setting,
    block,
    documented_curl,
    documented_request,
    settings_table,
    table,
)
from support import ENDPOINT, REPOSITORY, SERVICE_DIR, Json, Reply, StandIn, search_then_select, web_api

REQUIRED: Final[dict[str, str]] = {"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_MODEL": "test-model"}
COMPANIONS: Final[dict[str, dict[str, str]]] = {
    "LLM_API_REQUEST_TIMEOUT_SECONDS": {"LLM_API_BODY_TIMEOUT_SECONDS": "1"},
    "LLM_API_MAX_CONCURRENT_SEARCHES": {"LLM_API_LLM_WORKERS": "64"},
    "LLM_API_LLM_WORKERS": {"LLM_API_MAX_CONCURRENT_SEARCHES": "1"},
}
CANARY: Final[str] = "canary$value"
SECRET: Final[re.Pattern[bytes]] = re.compile(
    rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|aws_secret_access_key['\"]?\s*[=:]\s*['\"]?[A-Za-z0-9/+]{40}\b",
    re.IGNORECASE,
)


class RecordingEnvironment(Mapping[str, str]):
    def __init__(self, values: dict[str, str]) -> None:
        self._values: dict[str, str] = values
        self.names: set[str] = set()

    def __getitem__(self, name: str) -> str:
        self.names.add(name)
        return self._values[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)


def startup_warnings(environment: dict[str, str]) -> str:
    stderr = StringIO()
    with mock.patch.dict(os.environ, environment, clear=True), redirect_stderr(stderr):
        create()
    return stderr.getvalue()


class SettingsTableTest(unittest.TestCase):
    def test_documented_names_equal_the_settings_the_service_reads(self) -> None:
        names: set[str] = set()
        for provider in ("keyword", "anthropic", "openai-compatible"):
            env = RecordingEnvironment(REQUIRED | {
                "LLM_PROVIDER": provider,
                "OPENAI_COMPATIBLE_BASE_URL": "https://example.test/v1",
                "OPENAI_COMPATIBLE_MODEL": "test-model",
            })
            load_settings(env)
            names.update(env.names)
        mentioned: set[str] = {entry.name for entry in settings_table()}
        mentioned.update(row[0].strip("`") for row in table("Settings", "Variable"))
        self.assertEqual(mentioned, names)

    def test_documented_numeric_defaults_match_empty_and_unset_values(self) -> None:
        baseline: Settings = load_settings({})
        self.assertEqual(baseline, load_settings({setting.name: "" for setting in settings_table()}))
        for setting in settings_table():
            with self.subTest(name=setting.name):
                self.assertEqual(getattr(baseline, setting.field), setting.default)

    def test_documented_limits_warn_only_outside_the_range(self) -> None:
        self.assertEqual(len(settings_table()), 20)
        for setting in settings_table():
            extra: dict[str, str] = COMPANIONS.get(setting.name, {})
            for value in (setting.low, setting.high):
                with self.subTest(name=setting.name, value=value):
                    loaded: Settings = load_settings(extra | {setting.name: str(value)})
                    self.assertEqual(getattr(loaded, setting.field), value)
            for value in (setting.low - 1, setting.high + 1, CANARY):
                with self.subTest(name=setting.name, value=value):
                    environment = extra | {setting.name: str(value)}
                    message: str = startup_warnings(environment)
                    self.assertIn(f"\033[1;31mWARNING: {setting.name}: ", message)
                    self.assertTrue(message.rstrip().endswith("\033[0m"))
                    self.assertNotIn(CANARY, message)
                    with redirect_stderr(StringIO()):
                        loaded = load_settings(environment)
                    expected = value if isinstance(value, int) and value > 0 else setting.default
                    self.assertEqual(getattr(loaded, setting.field), expected)

    def test_documented_relations_between_settings_warn_at_startup(self) -> None:
        relations: dict[str, tuple[str, int]] = {
            "LLM_API_REQUEST_TIMEOUT_SECONDS": ("LLM_API_BODY_TIMEOUT_SECONDS", 10),
            "LLM_API_LLM_WORKERS": ("LLM_API_MAX_CONCURRENT_SEARCHES", 9),
        }
        for name, (other, value) in relations.items():
            with self.subTest(name=name):
                message: str = startup_warnings({other: str(value), name: str(value - 1)})
                self.assertIn(f"\033[1;31mWARNING: {name}: ", message)


class DocumentedExamplesTest(unittest.TestCase):
    def test_documented_request_answers_exactly_the_documented_response(self) -> None:
        method, path, headers, body = documented_request()
        expected: Json = json.loads(block("Search protocol", "json"))
        products: list[Json] = expected["results"]
        with StandIn(search_then_select(["קומקום"], ["1"])) as llm:
            with StandIn(web_api(*products)) as catalog:
                with DocumentedService({"TEST_LLM_URL": llm.url, "WEB_API_BASE_URL": catalog.url}) as service:
                    reply: Reply = service.request(method, path, body, headers)
        self.assertEqual((reply.status, reply.json), (200, expected))
        self.assertEqual(list(reply.json), list(expected))

    @unittest.skipUnless(shutil.which("curl"), "curl is not installed")
    def test_documented_readiness_curl_works_without_dependencies(self) -> None:
        words: list[str] = documented_curl(0)
        with DocumentedService() as service:
            words[-1] = words[-1].replace(":8010/", f":{service.port}/")
            result = subprocess.run(
                [*words, "--silent", "--noproxy", "*", "--max-time", "20"],
                capture_output=True, timeout=30,
            )
        self.assertEqual((result.returncode, result.stdout), (0, b'{"status":"ok"}'), result.stderr)

    def test_documented_statuses_equal_the_statuses_the_service_can_answer(self) -> None:
        documented: set[int] = {int(row[0]) for row in table("Search protocol", "Status")}
        self.assertEqual(documented, {outcome.status for outcome in Outcome})

    def test_documented_endpoint_equals_the_endpoint(self) -> None:
        method, path, _, _ = documented_request()
        self.assertEqual((method, path), ("POST", ENDPOINT))


class DocumentedCommandsTest(unittest.TestCase):
    def test_documented_test_command_runs_from_repository_root(self) -> None:
        words: list[str] = shlex.split(block("Verification", "sh").replace("$VENV", sys.prefix))
        self.assertEqual(words[0], "PYTHONPATH=services/llm-api")
        result = subprocess.run(
            [*words[1:], "-p", Path(__file__).name, "-k", "test_documented_endpoint_equals_the_endpoint"],
            cwd=REPOSITORY, env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SERVICE_DIR)},
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_installed_packages_equal_the_pinned_packages(self) -> None:
        self.assertEqual(sys.version_info[:2], (3, 14))
        installed: dict[str, str] = {
            item.metadata["Name"].lower().replace("_", "-"): item.version
            for item in importlib.metadata.distributions(path=[
                path for path in sys.path if path.startswith(sys.prefix)
            ])
        }
        self.assertEqual(installed, pinned(SERVICE_DIR / "requirements.txt"))

    def test_standalone_and_container_packages_have_the_same_hashes(self) -> None:
        container: list[str] = entries(REPOSITORY / "docker/llm-api/requirements.txt")
        self.assertEqual(entries(SERVICE_DIR / "requirements.txt"), container)


class SecretsTest(unittest.TestCase):
    def test_repository_files_hold_no_credential(self) -> None:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=REPOSITORY, capture_output=True, check=True,
        ).stdout.decode().split("\0")
        paths: list[Path] = [REPOSITORY / name for name in listed if name and not name.startswith("tests/")]
        paths += [path for path in SERVICE_DIR.rglob("*") if "__pycache__" not in path.parts]
        found: list[str] = [
            str(path) for path in paths
            if path.is_file() and not path.is_symlink() and SECRET.search(path.read_bytes())
        ]
        self.assertEqual(found, [])


def entries(path: Path) -> list[str]:
    text: str = re.sub(r"(?m)^\s*#.*\n", "", path.read_text("utf-8")).replace("\\\n", " ")
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]


def pinned(path: Path) -> dict[str, str]:
    return dict(entry.split()[0].split("==") for entry in entries(path))
