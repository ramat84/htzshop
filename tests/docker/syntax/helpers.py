from __future__ import annotations

import json

import os

import re

import subprocess

import tempfile

from collections.abc import Mapping, Sequence

from dataclasses import dataclass

from pathlib import Path

from typing import Any, Final

import support

PROJECT: Final[str] = os.environ.get("HTZT_SYNTAX_PROJECT", "htzt-syntax")

REPOSITORY: Final[Path] = support.REPOSITORY

HOST_ONLY_VARIABLES: Final[tuple[str, ...]] = (
    "COMPOSE_ENV_FILES",
    "COMPOSE_PATH_SEPARATOR",
    "COMPOSE_PROJECT_DIRECTORY",
)

SHELL_SCRIPTS: Final[Mapping[str, str]] = {
    "docker/common/check-listening": "sh",
    "docker/db/entrypoint": "bash",
    "docker/llm-api/entrypoint": "sh",
    "docker/web/entrypoint": "bash",
    "scripts/create-secrets.sh": "bash",
    "scripts/start-sandbox.sh": "bash",
    "scripts/start.sh": "bash",
}

DOCUMENTS: Final[tuple[str, ...]] = (
    "docs/code/docker-local.md",
    "docs/code/docker-sandbox.md",
)

def read(relative_path: str) -> str:
    return (REPOSITORY / relative_path).read_text(encoding="utf-8")

def files_under(relative_directory: str) -> list[str]:
    directory: Path = REPOSITORY / relative_directory
    return sorted(
        path.relative_to(REPOSITORY).as_posix()
        for path in directory.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )

def environment(settings: Mapping[str, str] | None = None) -> dict[str, str]:
    cleaned: dict[str, str] = support.clean_environment()
    name: str
    for name in list(cleaned):
        if name.startswith("AWS_") or name in HOST_ONLY_VARIABLES:
            del cleaned[name]
    cleaned.update(settings or {})
    return cleaned

def compose_config(
    *,
    dev: bool,
    settings: Mapping[str, str] | None = None,
    env_file_lines: Sequence[str] = (),
    global_options: Sequence[str] = (),
) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix=f"{PROJECT}-env-") as directory:
        env_file: Path = Path(directory) / "settings.env"
        env_file.write_text("".join(f"{line}\n" for line in env_file_lines), encoding="utf-8")
        files: list[str] = ["--env-file", str(env_file)]
        if dev:
            files += ["--env-file", support.DEV_ENV_FILE]
        return support.run(
            ["docker", "compose", *files, *global_options, "config", "--format", "json"],
            environment=environment(settings),
        )

def rendered(
    *,
    dev: bool,
    settings: Mapping[str, str] | None = None,
    env_file_lines: Sequence[str] = (),
    global_options: Sequence[str] = (),
) -> dict[str, Any]:
    result: subprocess.CompletedProcess[str] = compose_config(
        dev=dev,
        settings=settings,
        env_file_lines=env_file_lines,
        global_options=global_options,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"expected the Compose configuration (dev={dev}) to render, got exit "
            f"{result.returncode}:\n{result.stderr}"
        )
    configuration: dict[str, Any] = json.loads(result.stdout)
    return configuration

def name_value_map(entries: Sequence[str] | Mapping[str, Any]) -> dict[str, str]:
    if isinstance(entries, Mapping):
        return {
            name: value[0] if isinstance(value, list) else value
            for name, value in entries.items()
        }
    pairs: list[list[str]] = [re.split(r"[=:]", entry, maxsplit=1) for entry in entries]
    return {pair[0]: pair[1] for pair in pairs}

@dataclass(frozen=True)
class Instruction:
    stage: str
    keyword: str
    arguments: str

def dockerfile_instructions() -> list[Instruction]:
    instructions: list[Instruction] = []
    stage: str = ""
    pending: str = ""
    line: str
    for line in read("Dockerfile").splitlines():
        stripped: str = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            pending += stripped[:-1].rstrip() + " "
            continue
        logical: str = pending + stripped
        pending = ""
        parts: list[str] = logical.split(maxsplit=1)
        keyword: str = parts[0].upper()
        arguments: str = parts[1] if len(parts) > 1 else ""
        if keyword == "FROM":
            stage = arguments.split()[-1]
        instructions.append(Instruction(stage, keyword, arguments))
    return instructions

def pinned_bases() -> dict[str, str]:
    return dict(
        instruction.arguments.split("=", 1)
        for instruction in dockerfile_instructions()
        if instruction.keyword == "ARG" and not instruction.stage
    )
