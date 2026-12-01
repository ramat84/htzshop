from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

import support

PROJECT: Final[str] = os.environ.get("HTZT_SYNTAX_PROJECT", "htzt-syntax")
SUBNET_PREFIX: Final[str] = os.environ.get("HTZT_SYNTAX_SUBNET_PREFIX", "10.245")
WEB_PORT: Final[str] = os.environ.get("HTZT_SYNTAX_WEB_PORT", "18245")
DEFAULT_PREFIX: Final[str] = "10.213"
REPOSITORY: Final[Path] = support.REPOSITORY

NON_DEV_SETTINGS: Final[Mapping[str, str]] = {
    "AWS_REGION": "eu-central-1",
    "BEDROCK_MODEL_ID": "example.syntax-model-v1:0",
}
HOST_ONLY_VARIABLES: Final[tuple[str, ...]] = (
    "COMPOSE_ENV_FILES",
    "COMPOSE_PATH_SEPARATOR",
    "COMPOSE_PROJECT_DIRECTORY",
)

SERVICE_SCRIPTS: Final[Mapping[str, Mapping[str, str]]] = {
    "web": {
        "check-listening": "docker/common/check-listening",
        "idle": "docker/common/idle",
        "web-entrypoint": "docker/web/entrypoint",
    },
    "website-api": {
        "check-listening": "docker/common/check-listening",
        "idle": "docker/common/idle",
    },
    "llm-api": {
        "check-listening": "docker/common/check-listening",
        "idle": "docker/common/idle",
        "llm-api-entrypoint": "docker/llm-api/entrypoint",
    },
    "db": {
        "check-listening": "docker/common/check-listening",
        "db-entrypoint": "docker/db/entrypoint",
    },
    "aws-emulator": {
        "check-listening": "docker/common/check-listening",
        "aws-emulator-entrypoint": "docker/aws-emulator/entrypoint",
    },
}

SHELL_SCRIPTS: Final[Mapping[str, str]] = {
    "docker/aws-emulator/entrypoint": "sh",
    "docker/common/check-listening": "sh",
    "docker/common/idle": "sh",
    "docker/db/entrypoint": "sh",
    "docker/llm-api/entrypoint": "sh",
    "docker/web/entrypoint": "bash",
    "scripts/create-secrets.sh": "bash",
    "scripts/start-sandbox.sh": "bash",
    "scripts/start.sh": "bash",
}

DOCKER_FILES: Final[frozenset[str]] = frozenset(
    {
        "docker/aws-emulator/entrypoint",
        "docker/common/check-listening",
        "docker/common/idle",
        "docker/db/entrypoint",
        "docker/llm-api/entrypoint",
        "docker/llm-api/mode-default.env",
        "docker/llm-api/requirements.txt",
        "docker/llm-api/resolv.conf",
        "docker/modes/dev.env",
        "docker/php/php.ini",
        "docker/web/entrypoint",
        "docker/web/nginx.conf.template",
        "docker/web/php-fpm.conf",
    }
)

DOCUMENTS: Final[tuple[str, ...]] = (
    "docs/code/docker-local.md",
    "docs/code/docker-sandbox.md",
    "docs/code/docker-aws.md",
)

ROOT_FILES: Final[tuple[str, ...]] = (
    "Dockerfile",
    "docker-compose.yml",
    ".dockerignore",
    ".env.example",
    ".gitignore",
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


def task_files() -> list[str]:
    return sorted(
        [name for name in ROOT_FILES if (REPOSITORY / name).is_file()]
        + files_under("docker")
        + [name for name in SHELL_SCRIPTS if name.startswith("scripts/")]
        + [name for name in DOCUMENTS if (REPOSITORY / name).is_file()]
        + files_under("tests/docker")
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
    merged: dict[str, str] = {**({} if dev else NON_DEV_SETTINGS), **(settings or {})}
    result: subprocess.CompletedProcess[str] = compose_config(
        dev=dev,
        settings=merged,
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


def image_tag(service: str) -> str:
    return f"{PROJECT}/{service}:test"


@cache
def build_image(service: str) -> str:
    tag: str = image_tag(service)
    support.run(
        ["docker", "build", "--target", service, "--tag", tag, "."],
        environment=environment(),
        timeout=600,
        check=True,
    )
    return tag


def remove_built_images() -> None:
    tags: list[str] = [image_tag(service) for service in support.DEV_SERVICES]
    support.run(["docker", "image", "rm", "--force", *tags], timeout=120)
    build_image.cache_clear()


class Container:
    def __init__(
        self,
        service: str,
        *command: str,
        entrypoint: str | None = None,
        options: Sequence[str] = (),
    ) -> None:
        self.name: str = f"{PROJECT}-{service}-{uuid.uuid4().hex[:8]}"
        override: list[str] = [] if entrypoint is None else ["--entrypoint", entrypoint]
        started: subprocess.CompletedProcess[str] = support.run(
            [
                "docker", "run", "--detach", "--name", self.name, "--network", "none",
                "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges:true",
                "--tmpfs", "/tmp:size=64m,mode=1777",
                *options, *override, build_image(service), *command,
            ],
        )
        if started.returncode != 0:
            self.remove()
            raise AssertionError(
                f"expected a throwaway {service} container to start:\n{started.stderr}"
            )

    def execute(self, *command: str) -> subprocess.CompletedProcess[str]:
        return support.run(["docker", "exec", self.name, *command], timeout=60)

    def logs(self) -> str:
        result: subprocess.CompletedProcess[str] = support.run(["docker", "logs", self.name])
        return result.stdout + result.stderr

    def remove(self) -> None:
        support.run(["docker", "rm", "--force", "--volumes", self.name], timeout=120)


@dataclass(frozen=True)
class Table:
    heading: str
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]

    def by_first_column(self) -> dict[str, tuple[str, ...]]:
        return {row[0]: row[1:] for row in self.rows}


def plain(cell: str) -> str:
    return cell.replace("`", "").replace("**", "").strip()


def split_row(line: str) -> tuple[str, ...]:
    cells: list[str] = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return tuple(plain(cell) for cell in cells)


def markdown_tables(text: str) -> list[Table]:
    tables: list[Table] = []
    heading: str = ""
    block: list[str] = []
    line: str
    for line in [*text.splitlines(), ""]:
        if line.startswith("|"):
            block.append(line)
            continue
        if len(block) >= 2:
            tables.append(
                Table(heading, split_row(block[0]), tuple(split_row(row) for row in block[2:]))
            )
        block = []
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
    return tables


def table(relative_path: str, *header: str) -> Table:
    candidate: Table
    for candidate in markdown_tables(read(relative_path)):
        if candidate.header[: len(header)] == header:
            return candidate
    raise AssertionError(f"expected a table with columns {header} in {relative_path}")


def code_blocks(relative_path: str) -> list[str]:
    return re.findall(r"^```[a-z]*\n(.*?)^```", read(relative_path), re.MULTILINE | re.DOTALL)
