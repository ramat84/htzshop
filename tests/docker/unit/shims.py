from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Final

UNEXPECTED_STATUS: Final[int] = 97


class Shim:
    def __init__(self, root: Path, arguments: list[str]) -> None:
        self.root: Path = root
        self.arguments: list[str] = arguments
        self.configuration: dict[str, Any] = json.loads(
            (root / "behaviour.json").read_text(encoding="utf-8")
        )

    def record(self, tool: str, **details: Any) -> None:
        entry: dict[str, Any] = {
            "tool": tool,
            "arguments": self.arguments,
            "directory": os.getcwd(),
            "environment": dict(os.environ),
            **details,
        }
        with (self.root / "calls.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")

    def option(self, tool: str, name: str, default: Any) -> Any:
        return self.configuration.get(tool, {}).get(name, default)


def compose_subcommand(arguments: list[str]) -> str:
    position: int = 1
    while position < len(arguments) and arguments[position] in {"--env-file", "-f"}:
        position += 2
    return arguments[position] if position < len(arguments) else ""


def docker(shim: Shim) -> int:
    shim.record("docker")
    if shim.arguments == ["compose", "version"]:
        return int(shim.option("docker", "version_status", 0))
    if shim.arguments[:1] == ["info"]:
        for runtime in shim.option("docker", "runtimes", ["runc"]):
            print(runtime)
        return int(shim.option("docker", "info_status", 0))
    if shim.arguments[:1] != ["compose"]:
        return UNEXPECTED_STATUS
    subcommand: str = compose_subcommand(shim.arguments)
    if subcommand == "config":
        return config(shim)
    if subcommand in ("up", "down"):
        return int(shim.option("docker", f"{subcommand}_status", 0))
    return UNEXPECTED_STATUS


def config(shim: Shim) -> int:
    real: str = shim.configuration["real_docker"]
    os.environ["DOCKER_HOST"] = shim.configuration["unreachable_engine"]
    os.environ["DOCKER_CONFIG"] = shim.configuration["docker_config"]
    mutation: str = shim.option("docker", "config_mutation", "")
    failure: str = shim.option("docker", "config_failure", "")
    if not mutation and not failure:
        sys.stdout.flush()
        os.execv(real, [real, *shim.arguments])
    if failure:
        print(failure, file=sys.stderr)
        return int(shim.option("docker", "config_status", 1))
    done: subprocess.CompletedProcess[str] = subprocess.run(
        [real, *shim.arguments], capture_output=True, text=True, check=False
    )
    sys.stderr.write(done.stderr)
    sys.stdout.write(mutate(mutation, done.stdout))
    return done.returncode


def mutate(name: str, text: str) -> str:
    lines: list[str] = text.splitlines(keepends=True)
    kind, _, target = name.partition(":")
    block: int = lines.index('  "x-settings": {\n')
    prefix: str = f'    "{target}": '
    keyed: list[int] = [
        number for number, line in enumerate(lines[block:], block) if line.startswith(prefix)
    ]
    if kind == "other_block":
        lines[block] = '  "x-other": {\n'
    elif kind == "missing_key":
        del lines[keyed[0]]
    elif kind == "duplicate_key":
        lines.insert(keyed[0], lines[keyed[0]])
    elif kind == "conflicting_key":
        lines.insert(keyed[0], f'    "{target}": "runc",\n')
    elif kind == "unknown_key":
        lines.insert(block + 1, '    "extra": "x",\n')
    elif kind == "secret_key":
        lines.insert(block + 1, '    "secret_path": "/x",\n')
    elif kind == "compact":
        return json.dumps(json.loads(text))
    elif kind == "indent4":
        return json.dumps(json.loads(text), indent=4) + "\n"
    elif kind == "no_secret_file":
        return text.replace('      "file": ', '      "path": ')
    elif kind == "no_resolver_target":
        return text.replace('"target": "/etc/resolv.conf"', '"target": "/etc/other"')
    elif kind == "resolver_twice":
        marker: str = '          "target": "/etc/resolv.conf"'
        position: int = next(
            number for number, line in enumerate(lines) if line.rstrip(",\n") == marker
        )
        lines[position + 1 : position + 1] = lines[position - 1 : position + 1]
    elif kind == "empty":
        return ""
    elif kind == "truncated":
        return "".join(lines[: block - 1])
    return "".join(lines)


def inner_docker(shim: Shim) -> int:
    if shim.arguments[:1] == ["info"]:
        shim.record("inner-docker")
        counter: Path = shim.root / "info-count"
        count: int = int(counter.read_text()) + 1 if counter.exists() else 1
        counter.write_text(str(count))
        return 1 if count <= int(shim.option("inner", "info_failures", 0)) else 0
    if shim.arguments[:2] == ["version", "--format"]:
        shim.record("inner-docker")
        print(shim.option("inner", "engine_version", "28.0.0"))
        return int(shim.option("inner", "engine_status", 0))
    if shim.arguments == ["compose", "version", "--short"]:
        shim.record("inner-docker")
        print(shim.option("inner", "compose_version", "2.33.1"))
        return int(shim.option("inner", "compose_status", 0))
    directory: Path = Path.cwd()
    files: dict[str, str] = {
        str(path.relative_to(directory)): path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(directory.rglob("*"))
        if path.is_file() and os.access(path, os.R_OK)
    }
    shim.record("inner-docker", files=files)
    for subcommand in ("up", "down"):
        if subcommand in shim.arguments:
            return int(shim.option("inner", f"{subcommand}_status", 0))
    return UNEXPECTED_STATUS


def sbx(shim: Shim) -> int:
    shim.record("sbx")
    command: list[str] = [item for item in shim.arguments[:1] if item != "--no-input"]
    command += shim.arguments[1:]
    joined: str = " ".join(command)
    for rule in shim.option("sbx", "failures", []):
        if rule["match"] in joined:
            print(rule.get("message", "simulated failure"), file=sys.stderr)
            return int(rule.get("status", 1))
    stall(shim, joined)
    sandboxes: Path = shim.root / "sandboxes"
    match command:
        case ["ls", "-q"]:
            for sandbox in sorted(sandboxes.iterdir()):
                print(sandbox.name)
            return 0
        case ["create", "--name", name, "--template", _, "shell"]:
            (sandboxes / name / "home").mkdir(parents=True)
            return 0
        case ["run", "--detach", "--name", name]:
            return 0 if (sandboxes / name).is_dir() else 1
        case ["exec", "-i", name, *inner]:
            return execute_in_sandbox(shim, sandboxes / name / "home", inner, None)
        case ["exec", name, *inner]:
            return execute_in_sandbox(shim, sandboxes / name / "home", inner, subprocess.DEVNULL)
        case ["port", "publish" | "unpublish" as action, name, specification]:
            return change_port(shim, action, name, specification)
    return UNEXPECTED_STATUS


SLEEPER: Final[str] = "import time; time.sleep(600)"


def remember(shim: Shim, pid: int) -> None:
    with (shim.root / "pids").open("a", encoding="ascii") as log:
        log.write(f"{pid}\n")


def spawn_descendant(shim: Shim) -> None:
    child: subprocess.Popen[bytes] = subprocess.Popen(
        [sys.executable, "-IB", "-c", SLEEPER, str(shim.root)], stdin=subprocess.DEVNULL
    )
    remember(shim, child.pid)


def stall(shim: Shim, joined: str) -> None:
    for rule in shim.option("sbx", "stalls", []):
        if rule["match"] not in joined:
            continue
        remember(shim, os.getpid())
        mode: str = rule["mode"]
        if mode == "ignore_term":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if mode in ("descendant", "ignore_term"):
            spawn_descendant(shim)
        if mode == "exit_with_descendant":
            spawn_descendant(shim)
            return
        sys.stdout.flush()
        time.sleep(600)


def execute_in_sandbox(shim: Shim, home: Path, command: list[str], stdin: int | None) -> int:
    if not home.is_dir():
        return 1
    environment: dict[str, str] = {
        "HOME": str(home),
        "PATH": shim.configuration["sandbox_path"],
    }
    return subprocess.run(
        command, cwd=home, env=environment, stdin=stdin, check=False, timeout=60
    ).returncode


def change_port(shim: Shim, action: str, name: str, specification: str) -> int:
    state: Path = shim.root / "published.json"
    published: list[list[str]] = json.loads(state.read_text()) if state.exists() else []
    entry: list[str] = [name, specification]
    if action == "publish":
        published.append(entry)
    elif entry in published:
        published.remove(entry)
    else:
        print("port is not published", file=sys.stderr)
        return 1
    state.write_text(json.dumps(published))
    return 0


def command(shim: Shim, tool: str) -> int:
    shim.record(tool)
    return int(shim.option(tool, "status", 0))


def uname(shim: Shim) -> int:
    values: dict[str, str] = {
        "-s": shim.option("uname", "system", "Linux"),
        "-r": shim.option("uname", "release", "6.0.0"),
    }
    print(values.get(" ".join(shim.arguments), "unexpected"))
    return 0


def server(shim: Shim, tool: str) -> int:
    def terminate(number: int, frame: object) -> None:
        (shim.root / f"terminated-{tool}").write_text(str(number))
        sys.exit(0)

    signal.signal(signal.SIGTERM, terminate)
    shim.record(tool, process=os.getpid())
    request: Path = shim.root / f"exit-{tool}"
    deadline: float = time.monotonic() + 30
    while time.monotonic() < deadline:
        if request.exists() and (content := request.read_text()):
            return int(content)
        time.sleep(0.02)
    return UNEXPECTED_STATUS


def main(root: Path, tool: str, arguments: list[str]) -> None:
    shim: Shim = Shim(root, arguments)
    match tool:
        case "docker":
            sys.exit(docker(shim))
        case "inner-docker":
            sys.exit(inner_docker(shim))
        case "sbx":
            sys.exit(sbx(shim))
        case "uname":
            sys.exit(uname(shim))
        case "php-fpm" | "nginx":
            sys.exit(server(shim, tool))
        case _:
            sys.exit(command(shim, tool))
