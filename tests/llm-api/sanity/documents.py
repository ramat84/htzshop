from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from typing import Final

from support import REPOSITORY, SERVICE_DIR, Service, clean_env, free_port

DOCUMENT: Final[str] = (REPOSITORY / "docs/code/llm-api.md").read_text("utf-8")
DESIGN: Final[str] = (REPOSITORY / "docs/plans/llm/design/llm-api.md").read_text("utf-8")


@dataclass(frozen=True)
class Setting:
    name: str
    default: int
    low: int
    high: int

    @property
    def field(self) -> str:
        return self.name.removeprefix("LLM_API_").lower()


def section(title: str) -> str:
    match: re.Match[str] | None = re.search(
        rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", DOCUMENT, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError(f"the document has no section {title!r}")
    return match[1]


def block(title: str, language: str) -> str:
    match: re.Match[str] | None = re.search(
        rf"^```{language}\n(.*?)^```", section(title), re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError(f"section {title!r} has no {language} block")
    return match[1]


def table(title: str, heading: str) -> list[list[str]]:
    rows: list[list[str]] = []
    reading: bool = False
    for line in section(title).splitlines():
        if line.startswith(f"| {heading} |"):
            reading = True
        elif reading and line.startswith("| ") and not line.startswith("| ---"):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
        elif reading and not line.startswith("|"):
            break
    if not rows:
        raise AssertionError(f"section {title!r} has no table headed {heading!r}")
    return rows


def settings_table() -> list[Setting]:
    settings: list[Setting] = []
    for names, default, allowed in table("Settings", "Limit"):
        values: list[str] = default.split(", ")
        variables: list[str] = re.findall(r"`([A-Z_]+)`", names)
        bounds: list[tuple[str, str]] = re.findall(r"(\d+) to (\d+)", allowed)
        for name, value, (low, high) in zip(variables, values, bounds, strict=True):
            settings.append(Setting(name, int(value), int(low), int(high)))
    return settings


class DocumentedService(Service):
    def __init__(self, settings: dict[str, str] | None = None) -> None:
        overrides: dict[str, str] = settings or {}
        llm_url: str | None = overrides.get("TEST_LLM_URL")
        if llm_url is None:
            overrides = {"LLM_PROVIDER": "keyword", **overrides}
        super().__init__(llm_url, overrides.get("WEB_API_BASE_URL", "http://127.0.0.1:1"), overrides)


def run_documented_start(settings: dict[str, str | None]) -> subprocess.CompletedProcess[str]:
    environment: dict[str, str] = clean_env()
    for name, value in settings.items():
        if value is None:
            environment.pop(name, None)
        else:
            environment[name] = value
    return subprocess.run(
        [sys.executable, "-m", "uvicorn", "--app-dir", str(SERVICE_DIR), "--factory",
         "llm_api.main:create", "--port", str(free_port())],
        cwd=REPOSITORY, env=environment, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=20,
    )


def documented_curl(position: int) -> list[str]:
    commands: list[str] = block("Run locally", "sh").replace("\\\n", " ").strip().splitlines()
    return shlex.split(commands[position])


def documented_request() -> tuple[str, str, dict[str, str], bytes]:
    command: list[str] = documented_curl(1)
    url: str = next(arg for arg in command if arg.startswith("http://"))
    field: str = command[command.index("-H") + 1]
    name, value = field.split(": ", 1)
    body: str = command[command.index("-d") + 1]
    assert isinstance(json.loads(body), dict)
    return "POST", "/" + url.split("/", 3)[3], {name: value}, body.encode()


def documented_headers() -> dict[str, str]:
    return {
        "content-type": "application/json",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
        "x-frame-options": "DENY",
        "referrer-policy": "no-referrer",
        "cross-origin-resource-policy": "same-origin",
        "connection": "close",
    }
