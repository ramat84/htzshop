from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from support import REPOSITORY, SERVICE_DIR, Json, Service, clean_env, free_port

DOCUMENT: Final[str] = (REPOSITORY / "docs/code/llm-api.md").read_text("utf-8")
DESIGN: Final[str] = (REPOSITORY / "docs/plans/llm/design/llm-api.md").read_text("utf-8")
ASSIGNMENT: Final[re.Pattern[str]] = re.compile(r"[A-Z_]+=.*", re.DOTALL)


@dataclass(frozen=True)
class Command:
    env: dict[str, str]
    argv: list[str]

    def option(self, name: str, default: str = "") -> str:
        return self.argv[self.argv.index(name) + 1] if name in self.argv else default

    def with_option(self, name: str, value: str) -> Command:
        position: int = self.argv.index(name) + 1
        return Command(self.env, [*self.argv[:position], value, *self.argv[position + 1 :]])


@dataclass(frozen=True)
class Setting:
    name: str
    default: str
    allowed: str

    @property
    def field(self) -> str:
        return self.name.removeprefix("LLM_API_").lower()

    @property
    def bounds(self) -> tuple[int, int] | None:
        match: re.Match[str] | None = re.match(r"(\d+) to (\d+)(?:,|$)", self.allowed)
        return (int(match[1]), int(match[2])) if match else None


def section(title: str, text: str = DOCUMENT) -> str:
    match: re.Match[str] | None = re.search(
        rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError(f"the document has no section {title!r}")
    return match[1]


def block(title: str, language: str, position: int = 0, text: str = DOCUMENT) -> str:
    blocks: list[str] = re.findall(rf"^```{language}\n(.*?)^```", section(title, text), re.MULTILINE | re.DOTALL)
    if len(blocks) <= position:
        raise AssertionError(f"section {title!r} has no {language} block {position}")
    return blocks[position]


def table(title: str, heading: str) -> list[list[str]]:
    rows: list[list[str]] = []
    reading: bool = False
    for line in section(title).splitlines():
        if line.startswith(f"| {heading} |"):
            reading = True
        elif reading and line.startswith("| "):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
        elif reading and not line.startswith("|"):
            break
    if not rows:
        raise AssertionError(f"section {title!r} has no table headed {heading!r}")
    return rows


def command(text: str) -> Command:
    words: list[str] = shlex.split(text.replace("\\\n", " ").replace("$VENV", sys.prefix))
    count: int = next(index for index, word in enumerate(words) if not ASSIGNMENT.fullmatch(word))
    assignments: dict[str, str] = dict(word.split("=", 1) for word in words[:count])
    return Command(assignments, words[count:])


def start_command() -> Command:
    return command(block("Run", "bash"))


def settings_table() -> list[Setting]:
    settings: list[Setting] = []
    for names, default, allowed, *_ in table("Settings", "Variable"):
        variables: list[str] = re.findall(r"`([A-Z_]+)`", names)
        pair: bool = len(variables) > 1
        defaults: list[str] = default.split(", ") if pair else [default]
        ranges: list[str] = allowed.split(", ") if pair else [allowed]
        for name, value, limits in zip(variables, defaults, ranges, strict=True):
            settings.append(Setting(name, value.strip("`"), limits))
    return settings


def documented_environment(settings: dict[str, str | None]) -> dict[str, str]:
    env: dict[str, str] = clean_env()
    del env["PYTHONPATH"]
    for name in ("AWS_REGION", "BEDROCK_MODEL_ID"):
        del env[name]
    env.update(start_command().env)
    for name, value in settings.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


def documented_arguments(port: int) -> list[str]:
    documented: Command = start_command().with_option("--port", str(port))
    return documented.with_option("--app-dir", str(SERVICE_DIR)).argv


class DocumentedService(Service):
    def __init__(self, settings: dict[str, str | None] | None = None) -> None:
        self.port: int = free_port()
        self._directory: Path = Path(tempfile.mkdtemp(prefix="llm-api-sanity-"))
        self._stdout: Path = self._directory / "stdout"
        self._stderr: Path = self._directory / "stderr"
        with self._stdout.open("wb") as out, self._stderr.open("wb") as err:
            self.process: subprocess.Popen[bytes] = subprocess.Popen(
                documented_arguments(self.port),
                cwd=REPOSITORY,
                env=documented_environment(settings or {}),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
            )
        self._wait_until_listening()


def run_documented_start(settings: dict[str, str | None]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        documented_arguments(free_port()),
        cwd=REPOSITORY,
        env=documented_environment(settings),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
    )


def runner_environment() -> dict[str, str]:
    return {"PATH": os.environ["PATH"], "LLM_API_UNDER_TEST": str(SERVICE_DIR)}


def documented_request() -> tuple[str, str, dict[str, str], bytes]:
    head, _, body = block("Request and response", "http").partition("\n\n")
    first, *header_lines = head.splitlines()
    method, path = first.split()
    headers: dict[str, str] = dict(line.split(": ", 1) for line in header_lines)
    return method, path, headers, body.strip().encode()


def documented_headers() -> dict[str, str]:
    line: str = next(line for line in DOCUMENT.splitlines() if line.startswith("Every answer also carries"))
    return {name.lower(): value for name, value in re.findall(r"`([A-Za-z-]+): ([^`]+)`", line)}
