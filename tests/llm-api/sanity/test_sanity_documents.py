from __future__ import annotations

import ast
import importlib.metadata
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Final
from unittest import mock
from urllib.parse import urlsplit

from llm_api.errors import Reason
from llm_api.main import create
from llm_api.messages import Outcome
from llm_api.settings import Settings, load_settings
from sanity.documents import (
    DESIGN,
    DOCUMENT,
    Command,
    DocumentedService,
    Setting,
    block,
    command,
    documented_request,
    runner_environment,
    section,
    settings_table,
    start_command,
    table,
)
from support import ENDPOINT, REPOSITORY, SERVICE_DIR, Json, Reply, StandIn, search_then_select, web_api

REQUIRED: Final[dict[str, str]] = {"AWS_REGION": "us-east-1", "BEDROCK_MODEL_ID": "test.model-v1:0"}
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


def start_message(environment: dict[str, str]) -> str:
    with mock.patch.dict(os.environ, environment, clear=True):
        try:
            create()
        except SystemExit as error:
            return str(error.code)
    return ""


def bounded_settings() -> list[tuple[Setting, int, int]]:
    return [(setting, *setting.bounds) for setting in settings_table() if setting.bounds is not None]


class SettingsTableTest(unittest.TestCase):
    def test_documented_names_equal_the_settings_the_service_reads(self) -> None:
        environment: RecordingEnvironment = RecordingEnvironment(dict(REQUIRED))
        load_settings(environment)
        self.assertEqual({setting.name for setting in settings_table()}, environment.names)

    def test_documented_defaults_equal_loaded_defaults_when_unset_and_when_empty(self) -> None:
        unset: Settings = load_settings(REQUIRED)
        empty: Settings = load_settings({setting.name: "" for setting in settings_table()} | REQUIRED)
        self.assertEqual(unset, empty)
        for setting in settings_table():
            if setting.default == "required":
                continue
            with self.subTest(name=setting.name):
                value: Json = getattr(unset, setting.field)
                if setting.field == "allowed_hosts":
                    self.assertEqual(value, frozenset(setting.default.split(",")))
                elif setting.default == "none":
                    self.assertIn(value, (None, ()))
                else:
                    self.assertEqual(str(value), setting.default)

    def test_documented_required_settings_are_refused_when_missing(self) -> None:
        required: set[str] = {setting.name for setting in settings_table() if setting.default == "required"}
        self.assertEqual(required, set(REQUIRED))
        for name in required:
            with self.subTest(name=name):
                environment: dict[str, str] = {key: value for key, value in REQUIRED.items() if key != name}
                self.assertEqual(start_message(environment), f"error: missing required setting {name}")

    def test_documented_bounds_are_accepted(self) -> None:
        self.assertEqual(len(bounded_settings()), 20)
        for setting, low, high in bounded_settings():
            for value in (low, high):
                with self.subTest(name=setting.name, value=value):
                    extra: dict[str, str] = COMPANIONS.get(setting.name, {})
                    loaded: Settings = load_settings(REQUIRED | extra | {setting.name: str(value)})
                    self.assertEqual(getattr(loaded, setting.field), value)

    def test_values_beyond_documented_bounds_stop_the_start_naming_the_setting(self) -> None:
        for setting, low, high in bounded_settings():
            for value in (low - 1, high + 1):
                with self.subTest(name=setting.name, value=value):
                    extra: dict[str, str] = COMPANIONS.get(setting.name, {})
                    message: str = start_message(REQUIRED | extra | {setting.name: str(value)})
                    self.assertTrue(message.startswith(f"error: invalid setting {setting.name}: "), message)

    def test_malformed_value_of_every_setting_stops_the_start_without_echoing_it(self) -> None:
        for setting in settings_table():
            with self.subTest(name=setting.name):
                message: str = start_message(REQUIRED | {setting.name: CANARY})
                self.assertTrue(message.startswith(f"error: invalid setting {setting.name}: "), message)
                self.assertNotIn(CANARY, message)

    def test_documented_relations_between_settings_stop_the_start(self) -> None:
        relations: dict[str, dict[str, str]] = {
            "LLM_API_REQUEST_TIMEOUT_SECONDS": {"LLM_API_BODY_TIMEOUT_SECONDS": "10"},
            "LLM_API_LLM_WORKERS": {"LLM_API_MAX_CONCURRENT_SEARCHES": "9"},
        }
        for name, (other, value) in ((name, *pair.items()) for name, pair in relations.items()):
            with self.subTest(name=name):
                message: str = start_message(REQUIRED | {other: value, name: str(int(value) - 1)})
                self.assertTrue(message.startswith(f"error: invalid setting {name}: "), message)


class DocumentedExamplesTest(unittest.TestCase):
    def test_documented_request_answers_exactly_the_documented_response(self) -> None:
        method, path, headers, body = documented_request()
        expected: Json = ast.literal_eval(block("Request and response", "json").strip())
        products: list[Json] = expected["results"]
        with StandIn(search_then_select(["ספה"], ["p1"])) as llm, StandIn(web_api(*products)) as catalog:
            settings: dict[str, str | None] = {
                "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": llm.url, "WEB_API_BASE_URL": catalog.url,
            }
            with DocumentedService(settings) as service:
                reply: Reply = service.request(method, path, body, headers)
        self.assertEqual((reply.status, reply.json), (200, expected))
        self.assertEqual(list(reply.json), list(expected))

    @unittest.skipUnless(shutil.which("curl"), "curl is not installed")
    def test_documented_curl_command_without_dependencies_answers_400_advice(self) -> None:
        words: list[str] = shlex.split(block("Run", "bash", 1))
        documented_port: str = start_command().option("--port")
        self.assertEqual(urlsplit(words[2]).port, int(documented_port))
        with DocumentedService() as service:
            words[2] = words[2].replace(f":{documented_port}", f":{service.port}")
            result = subprocess.run(
                [*words, "--silent", "--noproxy", "*", "--max-time", "20"],
                capture_output=True, timeout=30,
            )
        head, _, body = result.stdout.decode().replace("\r\n", "\n").partition("\n\n")
        self.assertTrue(head.startswith("HTTP/1.1 400 "), result.stdout)
        self.assertIn(f'"status_text":"{Outcome.IRRELEVANT.text}"'.replace('"iPhone', '\\"iPhone')[:60], body)

    def test_documented_statuses_equal_the_statuses_the_service_can_answer(self) -> None:
        documented: set[int] = {int(row[0]) for row in table("Request and response", "Status")}
        self.assertEqual(documented, {outcome.status for outcome in Outcome})

    def test_documented_log_reasons_equal_the_service_reasons(self) -> None:
        documented: list[str] = [
            name for row in table("Log", "Reason") for name in re.findall(r"`([a-z_0-9]+)`", row[0])
        ]
        self.assertEqual(sorted(documented), sorted(reason.value for reason in Reason))

    def test_documented_modules_equal_the_modules_of_the_service(self) -> None:
        documented: set[str] = set(re.findall(r"`([a-z_]+\.py)`", DOCUMENT.split("## Install")[0]))
        present: set[str] = {path.name for path in (SERVICE_DIR / "llm_api").glob("*.py")}
        self.assertEqual(documented, present - {"__init__.py"})

    def test_documented_endpoint_equals_the_endpoint(self) -> None:
        method, path, _, _ = documented_request()
        self.assertEqual((method, path), ("POST", ENDPOINT))


class DocumentedCommandsTest(unittest.TestCase):
    def test_start_command_equals_the_designed_start_command(self) -> None:
        self.assertEqual(start_command(), command(block("Operations", "bash", text=DESIGN)))

    def test_every_documented_flag_is_part_of_the_start_command(self) -> None:
        argv: list[str] = start_command().argv
        for flag, *_ in table("Run", "Flag"):
            words: list[str] = flag.strip("`").split()
            with self.subTest(flag=flag):
                position: int = argv.index(words[0])
                self.assertEqual(argv[position : position + len(words)], words)

    def test_server_limits_stay_above_the_default_settings_as_documented(self) -> None:
        settings: Settings = load_settings(REQUIRED)
        self.assertGreater(int(start_command().option("--limit-concurrency")), settings.max_open_requests)
        self.assertGreater(
            int(start_command().option("--timeout-graceful-shutdown")), settings.request_timeout_seconds + 2
        )

    def test_test_command_run_from_the_repository_root_runs_and_passes_one_test(self) -> None:
        documented: Command = command(block("Tests", "bash"))
        self.assertEqual(documented, command(section("Test notes", DESIGN).split("```bash\n")[1].split("```")[0]))
        self.assertEqual(documented.env["PYTHONPATH"], "services/llm-api")
        arguments: list[str] = [
            *documented.argv, "-p", Path(__file__).name, "-k", "test_documented_endpoint_equals_the_endpoint",
        ]
        result = subprocess.run(
            arguments,
            cwd=REPOSITORY,
            env=runner_environment() | documented.env | {"PYTHONPATH": str(SERVICE_DIR)},
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_install_commands_equal_the_designed_commands_and_name_an_existing_file(self) -> None:
        documented: str = block("Install", "bash")
        self.assertEqual(documented, block("Technology", "bash", text=DESIGN))
        self.assertIn("services/llm-api/requirements.txt", documented)
        self.assertTrue((SERVICE_DIR / "requirements.txt").is_file())

    def test_installed_packages_equal_the_pinned_packages(self) -> None:
        self.assertEqual(sys.version_info[:2], (3, 14))
        installed: dict[str, str] = {
            item.metadata["Name"].lower().replace("_", "-"): item.version
            for item in importlib.metadata.distributions(path=[
                path for path in sys.path if path.startswith(sys.prefix)
            ])
        }
        self.assertEqual(installed, pinned(SERVICE_DIR / "requirements.txt"))

    def test_last_seven_packages_equal_the_container_packages_with_hashes(self) -> None:
        container: list[str] = entries(REPOSITORY / "docker/llm-api/requirements.txt")
        self.assertEqual(entries(SERVICE_DIR / "requirements.txt")[-7:], container)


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
