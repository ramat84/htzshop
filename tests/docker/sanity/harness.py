from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any, Final

import support

PROJECT: Final[str] = "htzt-sanity"
SUBNET_PREFIX: Final[str] = "10.242"
WEB_PORT: Final[int] = 18242
CHECKOUT_PATHS: Final[tuple[str, ...]] = (
    ".dockerignore",
    ".env.example",
    ".gitignore",
    "Dockerfile",
    "docker-compose.yml",
    "docker",
    "scripts",
)
HEALTH_CHECKS: Final[dict[str, tuple[str, int]]] = {
    "web": (
        'kill -0 "$(cat /tmp/nginx.pid)" && kill -0 "$(cat /tmp/php-fpm.pid)" '
        "&& test -S /tmp/php-fpm.sock && check-listening 8080",
        20,
    ),
    "website-api": ('kill -0 "$(cat /tmp/idle.pid)"', 20),
    "llm-api": ('kill -0 "$(cat /tmp/idle.pid)"', 20),
    "db": ("check-listening 3306", 120),
    "aws-emulator": ("check-listening 4566", 30),
}


class CheckoutStack(support.Stack):
    def __init__(self) -> None:
        super().__init__(PROJECT, SUBNET_PREFIX, WEB_PORT)
        shutil.rmtree(self.secrets_directory)
        self.root: Path = Path(tempfile.mkdtemp(prefix=f"{PROJECT}-checkout-"))
        self.checkout: Path = self.root / "checkout"
        copy_checkout(self.checkout)
        self.shims: Path = self.root / "shims"
        write_refusing_sbx(self.shims)
        self.secrets_directory = self.checkout / "secrets"
        del self.settings["SECRETS_DIR"]
        if self.runtime == "runsc":
            del self.settings["CONTAINER_RUNTIME"]
        self.secret = ""

    def environment(self) -> dict[str, str]:
        search_path: str = f"{self.shims}{os.pathsep}{os.environ['PATH']}"
        return support.clean_environment({**self.settings, "PATH": search_path})

    def script(
        self, name: str, *arguments: str, timeout: float = 120
    ) -> CompletedProcess[str]:
        return support.run(
            [f"./scripts/{name}", *arguments],
            environment=self.environment(),
            directory=self.checkout,
            timeout=timeout,
        )

    def create_secret(self) -> None:
        result: CompletedProcess[str] = self.script("create-secrets.sh")
        if result.returncode != 0:
            raise AssertionError(
                f"expected create-secrets.sh to exit 0, got {result.returncode}: "
                f"{result.stderr[-2000:]}"
            )
        secret_file: Path = self.secrets_directory / "db_root_password"
        self.secret = secret_file.read_text(encoding="ascii")
        if len(self.secret) != 64:
            raise AssertionError(
                f"expected a 64 character secret, got {len(self.secret)} characters"
            )

    def compose(
        self,
        *arguments: str,
        dev: bool | None = None,
        timeout: float = 120,
        check: bool = False,
    ) -> CompletedProcess[str]:
        use_dev: bool = self.dev if dev is None else dev
        mode: list[str] = ["--env-file", support.DEV_ENV_FILE] if use_dev else []
        return support.run(
            ["docker", "compose", *mode, *arguments],
            environment=self.environment(),
            directory=self.checkout,
            timeout=timeout,
            check=check,
        )

    def destroy(self) -> None:
        try:
            self.down()
        finally:
            shutil.rmtree(self.root, ignore_errors=True)


def copy_checkout(target: Path) -> None:
    target.mkdir()
    for name in CHECKOUT_PATHS:
        source: Path = support.REPOSITORY / name
        if source.is_dir():
            shutil.copytree(source, target / name)
        else:
            shutil.copy2(source, target / name)


def write_refusing_sbx(directory: Path) -> None:
    directory.mkdir()
    shim: Path = directory / "sbx"
    shim.write_text(
        "#!/bin/sh\necho 'sanity tests never run sbx' >&2\nexit 97\n",
        encoding="ascii",
    )
    shim.chmod(0o755)


def image_names(stack: support.Stack) -> dict[str, str]:
    rendered: CompletedProcess[str] = stack.compose(
        "config", "--format", "json", dev=True, check=True
    )
    services: dict[str, Any] = json.loads(rendered.stdout)["services"]
    return {name: services[name]["image"] for name in support.DEV_SERVICES}


def project_containers(project: str, *, running_only: bool = False) -> list[str]:
    status: list[str] = ["--filter", "status=running"] if running_only else ["--all"]
    result: CompletedProcess[str] = support.run(
        [
            "docker",
            "ps",
            *status,
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--format",
            "{{.Names}}",
        ],
        check=True,
    )
    return sorted(result.stdout.split())


def wait_until(condition: Callable[[], bool], timeout: float) -> bool:
    deadline: float = time.monotonic() + timeout
    while True:
        if condition():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def is_healthy_since_start(details: dict[str, Any]) -> bool:
    state: dict[str, Any] = details["State"]
    health: dict[str, Any] = state.get("Health") or {}
    log: list[dict[str, Any]] = health.get("Log") or []
    if not state["Running"] or state["Restarting"] or not log:
        return False
    if health["Status"] != "healthy":
        return False
    checked: datetime = datetime.fromisoformat(log[-1]["Start"])
    return checked >= datetime.fromisoformat(state["StartedAt"])


def leaking_sources(secret: str, sources: Iterable[tuple[str, str]]) -> list[str]:
    if not secret:
        raise AssertionError("expected a generated secret to search for, got none")
    return [name for name, text in sources if secret in text]
