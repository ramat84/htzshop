from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any, Final

REPOSITORY: Final[Path] = Path(__file__).resolve().parents[2]
DEV_ENV_FILE: Final[str] = "docker/modes/dev.env"
SERVICES: Final[tuple[str, ...]] = ("db", "web", "website-api", "llm-api")
DEV_SERVICES: Final[tuple[str, ...]] = SERVICES
SETTING_NAMES: Final[tuple[str, ...]] = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "CATALOG_DIR",
    "CATALOG_FILENAME",
    "DB_ROOT_PASSWORD",
    "DB_PASSWORD",
    "HTZSHOP_BASE_PATH",
    "LLM_FORCE_HTTP",
    "LLM_PROVIDER",
    "OPENAI_COMPATIBLE_API_KEY",
    "OPENAI_COMPATIBLE_BASE_URL",
    "OPENAI_COMPATIBLE_MODEL",
    "WEB_API_BASE_URL",
    "LLM_API_BASE_URL",
    "AWS_REGION",
    "BEDROCK_MODEL_ID",
    "COMPOSE_FILE",
    "COMPOSE_ENV_FILES",
    "COMPOSE_PROFILES",
    "COMPOSE_PROJECT_NAME",
    "CONTAINER_RUNTIME",
    "LLM_API_RESOLV_CONF",
    "LLM_UPSTREAM_GATEWAY_MODE",
    "LLM_UPSTREAM_INTERNAL",
    "SANDBOX_NAME",
    "SANDBOX_TEMPLATE",
    "SECRETS_DIR",
    "SUBNET_PREFIX",
    "WEB_BIND_ADDRESS",
    "WEB_PORT",
)


def clean_environment(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    environment: dict[str, str] = {
        name: value for name, value in os.environ.items() if name not in SETTING_NAMES
    }
    environment.update(overrides or {})
    return environment


def run(
    arguments: Sequence[str],
    *,
    environment: Mapping[str, str] | None = None,
    directory: Path = REPOSITORY,
    timeout: float = 120,
    input_text: str | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    result: subprocess.CompletedProcess[str] = subprocess.run(
        list(arguments),
        cwd=directory,
        env=dict(environment) if environment is not None else clean_environment(),
        input=input_text,
        stdin=subprocess.DEVNULL if input_text is None else None,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"expected exit 0 from {' '.join(arguments)}, got {result.returncode}:\n"
            f"{result.stdout[-4000:]}\n{result.stderr[-4000:]}"
        )
    return result


@cache
def engine_runtimes() -> frozenset[str]:
    result: subprocess.CompletedProcess[str] = run(
        ["docker", "info", "--format", "{{json .Runtimes}}"], check=True
    )
    return frozenset(json.loads(result.stdout))


def require_engine() -> None:
    import unittest

    if run(["docker", "info", "--format", "{{.ServerVersion}}"]).returncode != 0:
        raise unittest.SkipTest("local Docker Engine is unavailable")


class Stack:
    def __init__(
        self,
        project: str,
        subnet_prefix: str,
        web_port: int,
        *,
        dev: bool = True,
        runtime: str | None = None,
        settings: Mapping[str, str] | None = None,
    ) -> None:
        self.project: str = project
        self.dev: bool = dev
        self.runtime: str = runtime or "runc"
        self.secrets_directory: Path = Path(tempfile.mkdtemp(prefix=f"{project}-secrets-"))
        self.secrets_directory.chmod(0o700)
        (self.secrets_directory / "test.env").touch()
        self.secret: str = secrets.token_hex(32)
        secret_file: Path = self.secrets_directory / "db_root_password"
        secret_file.write_text(self.secret, encoding="ascii")
        secret_file.chmod(0o444)
        self.settings: dict[str, str] = {
            "COMPOSE_PROJECT_NAME": project,
            "SUBNET_PREFIX": subnet_prefix,
            "WEB_PORT": str(web_port),
            "SECRETS_DIR": str(self.secrets_directory),
            "CONTAINER_RUNTIME": self.runtime,
            **(settings or {}),
        }

    @property
    def services(self) -> tuple[str, ...]:
        return DEV_SERVICES if self.dev else SERVICES

    def compose(
        self,
        *arguments: str,
        dev: bool | None = None,
        timeout: float = 120,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        use_dev: bool = self.dev if dev is None else dev
        # An explicit empty environment file keeps checkout credentials out of tests.
        mode: list[str] = ["--env-file", str(self.secrets_directory / "test.env")]
        if self.runtime == "runsc":
            mode += ["-f", "docker-compose.yml", "-f", "docker-compose.runsc.yml"]
        if use_dev:
            mode += ["--env-file", DEV_ENV_FILE]
        return run(
            ["docker", "compose", *mode, *arguments],
            environment=clean_environment(self.settings),
            timeout=timeout,
            check=check,
        )

    def up(self, *arguments: str, timeout: float = 660) -> subprocess.CompletedProcess[str]:
        return self.compose(
            "up", "--build", "--wait", "--wait-timeout", "600", *arguments,
            timeout=timeout,
            check=True,
        )

    def leftovers(self) -> list[str]:
        label: str = f"label=com.docker.compose.project={self.project}"
        commands: dict[str, list[str]] = {
            "container": ["docker", "ps", "--all", "--quiet"],
            "network": ["docker", "network", "ls", "--quiet"],
            "volume": ["docker", "volume", "ls", "--quiet"],
        }
        return [
            f"{kind} {identifier}"
            for kind, command in commands.items()
            for identifier in run([*command, "--filter", label], check=True).stdout.split()
        ]

    def down(self) -> None:
        remaining: list[str] = []
        for _ in range(2):
            self.compose(
                "down", "--volumes", "--remove-orphans", dev=True, timeout=300, check=True
            )
            remaining = self.leftovers()
            if not remaining:
                return
        raise AssertionError(f"expected {self.project} to be removed, still there: {remaining}")

    def destroy(self) -> None:
        try:
            self.down()
        finally:
            shutil.rmtree(self.secrets_directory, ignore_errors=True)

    def container_id(self, service: str) -> str:
        result: subprocess.CompletedProcess[str] = self.compose(
            "ps", "--all", "--quiet", service, dev=True, check=True
        )
        identifier: str = result.stdout.strip()
        if not identifier:
            raise AssertionError(f"expected a container for service {service}, found none")
        return identifier

    def inspect(self, service: str) -> dict[str, Any]:
        result: subprocess.CompletedProcess[str] = run(
            ["docker", "inspect", self.container_id(service)], check=True
        )
        details: dict[str, Any] = json.loads(result.stdout)[0]
        return details

    def execute(
        self, service: str, *command: str, timeout: float = 60
    ) -> subprocess.CompletedProcess[str]:
        return run(["docker", "exec", self.container_id(service), *command], timeout=timeout)
