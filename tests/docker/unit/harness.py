from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

import support
from unit import shims

UNIT_DIRECTORY: Final[Path] = Path(__file__).resolve().parent
TASK_FILES: Final[tuple[str, ...]] = (
    ".dockerignore",
    ".env.example",
    "Dockerfile",
    "docker",
    "docker-compose.yml",
    "docker-compose.runsc.yml",
    "migration/products.sql",
    "migration/products_import_guard.sql",
    "src/index.php",
    "scripts",
)
HOST_TOOLS: Final[tuple[str, ...]] = (
    "awk",
    "bash",
    "cat",
    "chmod",
    "cp",
    "dirname",
    "grep",
    "mkdir",
    "od",
    "python3",
    "rm",
    "sh",
    "sleep",
    "tar",
    "touch",
    "timeout",
    "tr",
    "uname",
)
RESERVED_PORT: Final[int] = 18241
UNREACHABLE_ENGINE: Final[str] = "unix:///nonexistent/htzt-unit.sock"
SECRET_NAME: Final[str] = "db_root_password"
KVM_DEVICE: Final[str] = "/dev/kvm"


@dataclass(frozen=True)
class Call:
    tool: str
    arguments: list[str]
    directory: str
    environment: dict[str, str]
    files: dict[str, str]
    process: int

    @property
    def subcommand(self) -> str:
        if self.arguments[:1] != ["compose"]:
            return self.arguments[0] if self.arguments else ""
        return shims.compose_subcommand(self.arguments)


@cache
def compose_available() -> bool:
    docker: str | None = shutil.which("docker")
    if docker is None:
        return False
    return support.run([docker, "compose", "version"]).returncode == 0


def require_compose() -> None:
    if not compose_available():
        raise unittest.SkipTest(
            "design prerequisite not met: the Docker CLI with Compose is not available"
        )


def kvm_accessible() -> bool:
    return os.access(KVM_DEVICE, os.R_OK | os.W_OK)


def wait_until(condition: Callable[[], bool], what: str, timeout: float = 10) -> None:
    deadline: float = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"expected {what} within {timeout} s")
        time.sleep(0.02)


def restore_signals() -> None:
    for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
        signal.signal(number, signal.SIG_DFL)


class Workspace:
    def __init__(self) -> None:
        self.root: Path = Path(tempfile.mkdtemp(prefix="htzt-unit-")).resolve()
        self.repository: Path = self.root / "repository"
        self.home: Path = self.root / "home"
        self.tools: Path = self.root / "tools"
        self.shims: Path = self.root / "shims"
        self.sandbox_shims: Path = self.root / "sandbox-shims"
        self.state: Path = self.root / "state"
        self.sandboxes: Path = self.state / "sandboxes"
        self.docker_config: Path = self.root / "docker-config"
        self.behaviour: dict[str, Any] = {}
        for directory in (
            self.repository,
            self.home,
            self.tools,
            self.shims,
            self.sandbox_shims,
            self.sandboxes,
            self.docker_config,
        ):
            directory.mkdir(parents=True)
        self._copy_task_files()
        self._link_tools()
        self._configure_docker()
        self.configure()

    def _copy_task_files(self) -> None:
        for name in TASK_FILES:
            source: Path = support.REPOSITORY / name
            if source.is_dir():
                shutil.copytree(source, self.repository / name)
            else:
                (self.repository / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, self.repository / name)

    def _link_tools(self) -> None:
        for name in HOST_TOOLS:
            found: str | None = shutil.which(name)
            if found is None:
                raise AssertionError(f"expected the host tool {name} on PATH, found none")
            (self.tools / name).symlink_to(found)

    def _configure_docker(self) -> None:
        user_directory: Path = Path(
            os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker"))
        )
        configuration: dict[str, list[str]] = {
            "cliPluginsExtraDirs": [str(user_directory / "cli-plugins")]
        }
        (self.docker_config / "config.json").write_text(
            json.dumps(configuration), encoding="utf-8"
        )

    def configure(self, **sections: Mapping[str, Any]) -> None:
        for name, section in sections.items():
            self.behaviour.setdefault(name, {}).update(section)
        content: dict[str, Any] = {
            **self.behaviour,
            "real_docker": shutil.which("docker") or "",
            "unreachable_engine": UNREACHABLE_ENGINE,
            "docker_config": str(self.docker_config),
            "sandbox_path": f"{self.sandbox_shims}:{self.tools}",
        }
        (self.state / "behaviour.json").write_text(json.dumps(content), encoding="utf-8")

    def install_shim(self, tool: str, path: Path | None = None) -> Path:
        target: Path = path or self.shims / tool
        name: str = "inner-docker" if target.parent == self.sandbox_shims else tool
        target.write_text(
            f"#!{sys.executable} -IB\n"
            "import sys\n"
            f"sys.path.insert(0, {str(UNIT_DIRECTORY)!r})\n"
            "from pathlib import Path\n"
            "import shims\n"
            f"shims.main(Path({str(self.state)!r}), {name!r}, sys.argv[1:])\n",
            encoding="utf-8",
        )
        target.chmod(0o755)
        return target

    def install_docker(self) -> None:
        self.install_shim("docker")

    def install_sandbox(self) -> None:
        self.install_docker()
        self.install_shim("sbx")
        self.install_shim("docker", self.sandbox_shims / "docker")
        if not kvm_accessible():
            self.install_shim("uname")
            self.configure(uname={"system": "Darwin"})

    def environment(self, overrides: Mapping[str, str] | None = None) -> dict[str, str]:
        environment: dict[str, str] = {
            "PATH": f"{self.shims}:{self.tools}",
            "HOME": str(self.home),
            "LANG": "C.UTF-8",
            "DOCKER_HOST": UNREACHABLE_ENGINE,
            **(overrides or {}),
        }
        reachable: str | None = shutil.which("sbx", path=environment["PATH"])
        if reachable is not None and Path(reachable).parent != self.shims:
            raise AssertionError(f"expected the real sbx to be unreachable, found {reachable}")
        return environment

    def run(
        self,
        command: Sequence[str | Path],
        environment: Mapping[str, str] | None = None,
        directory: Path | None = None,
        timeout: float = 60,
    ) -> subprocess.CompletedProcess[str]:
        return support.run(
            [str(item) for item in command],
            environment=self.environment(environment),
            directory=directory or self.repository,
            timeout=timeout,
        )

    def script(
        self,
        name: str,
        *arguments: str,
        environment: Mapping[str, str] | None = None,
        directory: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.run(
            [self.repository / "scripts" / name, *arguments], environment, directory
        )

    def start_process(
        self, command: Sequence[str | Path], environment: Mapping[str, str] | None = None
    ) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [str(item) for item in command],
            cwd=self.repository,
            env=self.environment(environment),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            preexec_fn=restore_signals,
        )

    def calls(self, tool: str | None = None) -> list[Call]:
        log: Path = self.state / "calls.jsonl"
        if not log.exists():
            return []
        entries: list[Call] = []
        for line in log.read_text(encoding="utf-8").splitlines():
            data: dict[str, Any] = json.loads(line)
            if tool is None or data["tool"] == tool:
                entries.append(
                    Call(
                        data["tool"],
                        data["arguments"],
                        data["directory"],
                        data["environment"],
                        data.get("files", {}),
                        data.get("process", 0),
                    )
                )
        return entries

    def forget_calls(self) -> None:
        (self.state / "calls.jsonl").unlink(missing_ok=True)
        (self.state / "info-count").unlink(missing_ok=True)

    def engine_calls(self, subcommand: str) -> list[Call]:
        return [call for call in self.calls("docker") if call.subcommand == subcommand]

    def write_secret(self, directory: Path | None = None, content: str | None = None) -> str:
        target: Path = directory or self.repository / "secrets"
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        value: str = secrets.token_hex(32) if content is None else content
        file: Path = target / SECRET_NAME
        file.write_text(value, encoding="ascii")
        file.chmod(0o444)
        return value

    def write_file(self, path: str, content: str) -> Path:
        file: Path = self.repository / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    def rewrite(self, path: str, replacements: Mapping[str, str]) -> Path:
        file: Path = self.repository / path
        content: str = file.read_text(encoding="utf-8")
        for old, new in replacements.items():
            if old not in content:
                raise AssertionError(f"expected {old} in {path} to redirect it for the test")
            content = content.replace(old, new)
        file.write_text(content, encoding="utf-8")
        return file

    def render(
        self,
        arguments: Sequence[str],
        environment: Mapping[str, str] | None = None,
        directory: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        real: str | None = shutil.which("docker")
        if real is None:
            raise AssertionError("expected the real docker CLI to render the configuration")
        return support.run(
            [real, "compose", *arguments, "config", "--format", "json"],
            environment={
                "PATH": f"{self.shims}:{self.tools}",
                "HOME": str(self.home),
                **(environment or {}),
                "DOCKER_HOST": UNREACHABLE_ENGINE,
                "DOCKER_CONFIG": str(self.docker_config),
            },
            directory=directory or self.repository,
        )

    def close(self) -> None:
        for path in self.root.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)
        shutil.rmtree(self.root)


class WorkspaceTestCase(unittest.TestCase):
    workspace: Workspace

    def setUp(self) -> None:
        self.workspace = self.new_workspace()

    def new_workspace(self) -> Workspace:
        workspace: Workspace = Workspace()
        self.addCleanup(workspace.close)
        return workspace

    def assert_status(
        self, result: subprocess.CompletedProcess[str], expected: int
    ) -> None:
        self.assertEqual(
            expected,
            result.returncode,
            f"expected exit {expected}, got {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
