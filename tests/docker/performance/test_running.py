from __future__ import annotations

import json
import re
import subprocess
import time
import unittest
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import support
from performance import measure

MEBIBYTE: Final[int] = 1024 * 1024
MEMORY_LIMITS: Final[dict[str, int]] = {
    "db": 768 * MEBIBYTE,
    "web": 256 * MEBIBYTE,
    "website-api": 256 * MEBIBYTE,
    "llm-api": 256 * MEBIBYTE,
    "aws-emulator": 256 * MEBIBYTE,
}
PROCESS_LIMITS: Final[dict[str, int]] = {
    "db": 1024,
    "web": 512,
    "website-api": 512,
    "llm-api": 512,
    "aws-emulator": 512,
}
UNITS: Final[dict[str, int]] = {"B": 1, "KiB": 1024, "MiB": MEBIBYTE, "GiB": 1024 * MEBIBYTE}
SETTLE_SECONDS: Final[float] = 30.0
SAMPLES: Final[int] = 5
SAMPLE_PAUSE_SECONDS: Final[float] = 2.0
OBSERVATION_SECONDS: Final[float] = 150.0
POLL_SECONDS: Final[float] = 0.5


@dataclass(frozen=True)
class Usage:
    memory: int
    processes: int
    restarts: int
    out_of_memory: bool


def to_bytes(text: str) -> int:
    match: re.Match[str] | None = re.fullmatch(r"([0-9.]+)\s*([KMG]?i?B)", text.strip())
    if match is None or match.group(2) not in UNITS:
        raise AssertionError(f"expected a binary memory size from docker stats, got {text!r}")
    return round(float(match.group(1)) * UNITS[match.group(2)])


def sample_stats(identifiers: dict[str, str]) -> dict[str, tuple[int, int]]:
    result: subprocess.CompletedProcess[str] = support.run(
        [
            "docker", "stats", "--no-stream", "--no-trunc", "--format", "{{json .}}",
            *identifiers.values(),
        ],
        check=True,
    )
    by_identifier: dict[str, str] = {value: key for key, value in identifiers.items()}
    samples: dict[str, tuple[int, int]] = {}
    for line in result.stdout.splitlines():
        entry: dict[str, str] = json.loads(line)
        samples[by_identifier[entry["ID"]]] = (
            to_bytes(entry["MemUsage"].split("/")[0]),
            int(entry["PIDs"]),
        )
    return samples


def visible_processes(stack: support.Stack, service: str) -> int:
    result: subprocess.CompletedProcess[str] = stack.execute(
        service, "sh", "-c", 'for entry in /proc/[0-9]*; do echo "$entry"; done'
    )
    if result.returncode != 0:
        raise AssertionError(f"expected a process list from {service}, got: {result.stderr}")
    return len(result.stdout.split()) - 1


def measure_idle(stack: support.Stack) -> dict[str, Usage]:
    identifiers: dict[str, str] = {
        service: stack.container_id(service) for service in stack.services
    }
    time.sleep(SETTLE_SECONDS)
    samples: list[dict[str, tuple[int, int]]] = []
    for _ in range(SAMPLES):
        samples.append(sample_stats(identifiers))
        time.sleep(SAMPLE_PAUSE_SECONDS)
    usage: dict[str, Usage] = {}
    measure.report(
        f"idle usage ({stack.runtime}), highest of {SAMPLES} samples taken "
        f"{SETTLE_SECONDS:.0f} s after the stack was healthy:"
    )
    for service in stack.services:
        details: dict[str, Any] = stack.inspect(service)
        memory: int = max(sample[service][0] for sample in samples)
        processes: int = max(sample[service][1] for sample in samples)
        usage[service] = Usage(
            memory=memory,
            processes=processes,
            restarts=details["RestartCount"],
            out_of_memory=details["State"]["OOMKilled"],
        )
        measure.report(
            f"  {service}: memory {memory / MEBIBYTE:.1f} "
            f"of {MEMORY_LIMITS[service] // MEBIBYTE} MiB "
            f"({100 * memory / MEMORY_LIMITS[service]:.0f} %), "
            f"process count against the limit {processes} of {PROCESS_LIMITS[service]} "
            f"({100 * processes / PROCESS_LIMITS[service]:.0f} %), "
            f"processes visible inside {visible_processes(stack, service)}"
        )
    return usage


def report_image_sizes(stack: support.Stack) -> None:
    measure.report("image sizes (reported by image inspect; sum of layer sizes in history):")
    for service in stack.services:
        image: str = stack.inspect(service)["Image"]
        size: int = int(
            support.run(
                ["docker", "image", "inspect", "--format", "{{.Size}}", image], check=True
            ).stdout
        )
        layers: int = sum(
            int(value)
            for value in support.run(
                ["docker", "history", "--human=false", "--format", "{{.Size}}", image], check=True
            ).stdout.split()
        )
        measure.report(f"  {service}: {size / 1e6:.1f} MB; layers {layers / 1e6:.1f} MB")


def healthy_after(details: dict[str, Any], before: dict[str, Any]) -> bool:
    state: dict[str, Any] = details["State"]
    if (
        details["RestartCount"] <= before["RestartCount"]
        or state["StartedAt"] == before["State"]["StartedAt"]
        or not state["Running"]
        or state["Restarting"]
        or state["Health"]["Status"] != "healthy"
    ):
        return False
    restarted: datetime = datetime.fromisoformat(state["StartedAt"])
    return any(
        entry["ExitCode"] == 0 and datetime.fromisoformat(entry["Start"]) >= restarted
        for entry in state["Health"]["Log"]
    )


class RunningStackTest(unittest.TestCase):
    stack: support.Stack
    idle: dict[str, Usage]

    @classmethod
    def setUpClass(cls) -> None:
        cls.stack = support.Stack(measure.PROJECT, measure.SUBNET_PREFIX, measure.WEB_PORT)
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.down()
        cls.stack.up(timeout=900)
        measure.report_host()
        report_image_sizes(cls.stack)
        cls.idle = measure_idle(cls.stack)

    def test_idle_memory_of_each_container_is_below_documented_limit(self) -> None:
        for service in self.stack.services:
            with self.subTest(service=service):
                usage: Usage = self.idle[service]
                self.assertGreater(usage.memory, 0, "expected a memory reading, got zero")
                self.assertLess(
                    usage.memory,
                    MEMORY_LIMITS[service],
                    f"expected {service} to idle below {MEMORY_LIMITS[service]} bytes, "
                    f"used {usage.memory}",
                )
                self.assertFalse(
                    usage.out_of_memory, f"expected no out-of-memory kill of {service}"
                )
                self.assertEqual(usage.restarts, 0, f"expected {service} to idle without restarts")

    def test_idle_process_count_of_each_container_is_below_documented_limit(self) -> None:
        for service in self.stack.services:
            with self.subTest(service=service):
                usage: Usage = self.idle[service]
                self.assertGreater(usage.processes, 0, "expected a process count, got zero")
                self.assertLess(
                    usage.processes,
                    PROCESS_LIMITS[service],
                    f"expected {service} to idle below {PROCESS_LIMITS[service]} processes, "
                    f"counted {usage.processes}",
                )

    def assert_restart_within_bound(self, service: str, kill: str) -> None:
        self.stack.compose(
            "up", "--no-build", "--no-recreate", "--wait", "--wait-timeout", "600",
            timeout=660,
            check=True,
        )
        identifier: str = self.stack.container_id(service)
        before: dict[str, Any] = self.stack.inspect(service)
        started: float = time.monotonic()
        killed: subprocess.CompletedProcess[str] = support.run(
            ["docker", "exec", identifier, "sh", "-c", kill]
        )
        details: dict[str, Any] = before
        recovered: bool = False
        elapsed: float = 0.0
        while not recovered and elapsed <= OBSERVATION_SECONDS:
            time.sleep(POLL_SECONDS)
            inspected: str = support.run(["docker", "inspect", identifier], check=True).stdout
            details = json.loads(inspected)[0]
            elapsed = time.monotonic() - started
            recovered = healthy_after(details, before)
        observed: str = (
            f"restart count {before['RestartCount']} -> {details['RestartCount']}, "
            f"status {details['State']['Status']}, health {details['State']['Health']['Status']}, "
            f"kill command exit {killed.returncode} {killed.stderr.strip()}"
        )
        measure.report(
            f"restart ({self.stack.runtime}) {service}: "
            f"{'healthy again' if recovered else 'not healthy again'} "
            f"{elapsed:.1f} s after the kill "
            f"(bound {measure.RESTART_BOUND_SECONDS:.0f} s)"
        )
        self.assertTrue(
            recovered,
            f"expected {service} restarted and healthy, "
            f"not seen after {elapsed:.1f} s: {observed}",
        )
        self.assertLessEqual(
            elapsed,
            measure.RESTART_BOUND_SECONDS,
            f"expected {service} healthy within {measure.RESTART_BOUND_SECONDS:.0f} s "
            f"of the kill, took {elapsed:.1f} s: {observed}",
        )

    def test_restart_of_db_after_main_exit_is_healthy_within_90_seconds(self) -> None:
        self.assert_restart_within_bound("db", "kill -TERM 1")

    def test_restart_of_web_after_nginx_kill_is_healthy_within_90_seconds(self) -> None:
        self.assert_restart_within_bound("web", 'kill -KILL "$(cat /tmp/nginx.pid)"')

    def test_restart_of_website_api_after_idle_kill_is_healthy_within_90_seconds(self) -> None:
        self.assert_restart_within_bound("website-api", 'kill -KILL "$(cat /tmp/idle.pid)"')

    def test_restart_of_llm_api_after_idle_kill_is_healthy_within_90_seconds(self) -> None:
        self.assert_restart_within_bound("llm-api", 'kill -KILL "$(cat /tmp/idle.pid)"')

    def test_restart_of_aws_emulator_after_main_exit_is_healthy_within_90_seconds(self) -> None:
        self.assert_restart_within_bound("aws-emulator", "kill -TERM 1")


if __name__ == "__main__":
    unittest.main()
