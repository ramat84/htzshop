from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import IO, Any, Final

import support
from performance import measure

COLD_IMAGE_PREFIX: Final[str] = "htzqa-performance/cold-"
COMMAND_TIMEOUT_SECONDS: Final[float] = 900.0


def all_and_unexecuted_runs(output: str) -> tuple[set[str], set[str]]:
    steps: dict[str, str] = {
        number: f"{stage} {command}"
        for number, stage, command in re.findall(
            r"^(#\d+) \[(?:\S+ )?(\S+) +\d+/\d+\] (RUN .*)$", output, re.MULTILINE
        )
    }
    cached: set[str] = set(re.findall(r"^(#\d+) CACHED$", output, re.MULTILINE))
    commands: set[str] = set(steps.values())
    executed: set[str] = {command for number, command in steps.items() if number not in cached}
    return commands, commands - executed


class ColdBuildStartTest(unittest.TestCase):
    stack: support.Stack

    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        directory: Path = Path(tempfile.mkdtemp(prefix=f"{measure.PROJECT}-cold-"))
        cls.addClassCleanup(shutil.rmtree, directory, True)
        override: Path = directory / "images.json"
        images: list[str] = [
            f"{COLD_IMAGE_PREFIX}{service}:local" for service in support.DEV_SERVICES
        ]
        override.write_text(
            json.dumps(
                {
                    "services": {
                        service: {"image": image}
                        for service, image in zip(support.DEV_SERVICES, images, strict=True)
                    }
                }
            ),
            encoding="ascii",
        )
        cls.addClassCleanup(support.run, ["docker", "image", "rm", "--force", *images])
        compose_files: str = os.pathsep.join(
            [str(support.REPOSITORY / "docker-compose.yml"), str(override)]
        )
        cls.stack = support.Stack(
            measure.PROJECT,
            measure.SUBNET_PREFIX,
            measure.WEB_PORT,
            settings={"COMPOSE_FILE": compose_files},
        )
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.down()
        configured: list[str] = cls.stack.compose("config", "--images", check=True).stdout.split()
        if sorted(configured) != sorted(images):
            raise AssertionError(
                f"expected only the temporary images {images} to be built, configured {configured}"
            )

    def test_cold_build_and_start_from_empty_storage_is_healthy_within_600_seconds(self) -> None:
        measure.report_host()
        build_started: float = time.monotonic()
        build: subprocess.CompletedProcess[str] = self.stack.compose(
            "--progress", "plain", "build", "--no-cache",
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=True,
        )
        build_seconds: float = time.monotonic() - build_started
        start_started: float = time.monotonic()
        self.stack.compose(
            "up", "--no-build", "--wait", "--wait-timeout", "600",
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=True,
        )
        start_seconds: float = time.monotonic() - start_started
        total_seconds: float = build_seconds + start_seconds
        measure.report(
            f"cold start ({self.stack.runtime}): no-cache build {build_seconds:.1f} s + "
            f"start from empty storage {start_seconds:.1f} s = {total_seconds:.1f} s "
            f"(bound {measure.STARTUP_BOUND_SECONDS:.0f} s; base images already on the engine)"
        )

        commands: set[str]
        unexecuted: set[str]
        commands, unexecuted = all_and_unexecuted_runs(f"{build.stdout}\n{build.stderr}")
        self.assertTrue(commands, "expected RUN steps in the plain build output, found none")
        self.assertEqual(
            unexecuted, set(), "expected a cold build, but RUN steps only came from the cache"
        )
        self.assertLessEqual(
            total_seconds,
            measure.STARTUP_BOUND_SECONDS,
            f"expected healthy within {measure.STARTUP_BOUND_SECONDS:.0f} s "
            f"including a cold build, took {total_seconds:.1f} s",
        )


class CachedBuildStartTest(unittest.TestCase):
    stack: support.Stack

    @classmethod
    def setUpClass(cls) -> None:
        support.require_engine()
        cls.stack = support.Stack(measure.PROJECT, measure.SUBNET_PREFIX, measure.WEB_PORT)
        cls.addClassCleanup(cls.stack.destroy)
        cls.stack.down()
        cls.stack.compose("build", timeout=COMMAND_TIMEOUT_SECONDS, check=True)

    def test_cached_build_start_from_empty_storage_is_healthy_within_600_seconds(self) -> None:
        volumes: str = support.run(
            [
                "docker", "volume", "ls", "--quiet",
                "--filter", f"label=com.docker.compose.project={self.stack.project}",
            ],
            check=True,
        ).stdout.strip()
        self.assertEqual(volumes, "", "expected empty storage before the start, found a volume")
        measure.report_host()
        events: IO[str]
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as events:
            watcher: subprocess.Popen[bytes] = subprocess.Popen(
                [
                    "docker", "events", "--format", "{{json .}}",
                    "--filter", f"label=com.docker.compose.project={self.stack.project}",
                    "--filter", "event=start",
                    "--filter", "event=health_status",
                ],
                stdin=subprocess.DEVNULL,
                stdout=events,
                stderr=subprocess.DEVNULL,
            )
            try:
                time.sleep(1.0)
                started_wall: float = time.time()
                started: float = time.monotonic()
                self.stack.up(timeout=COMMAND_TIMEOUT_SECONDS)
                total_seconds: float = time.monotonic() - started
                time.sleep(1.0)
            finally:
                watcher.terminate()
                watcher.wait(timeout=30)
            events.seek(0)
            lines: list[str] = events.read().splitlines()

        self.report_containers(lines, started_wall)
        measure.report(
            f"start from empty storage with cached build ({self.stack.runtime}): "
            f"{total_seconds:.1f} s (bound {measure.STARTUP_BOUND_SECONDS:.0f} s)"
        )
        self.assertLessEqual(
            total_seconds,
            measure.STARTUP_BOUND_SECONDS,
            f"expected healthy within {measure.STARTUP_BOUND_SECONDS:.0f} s, "
            f"took {total_seconds:.1f} s",
        )

    def report_containers(self, lines: list[str], started_wall: float) -> None:
        times: dict[str, dict[str, float]] = {}
        for line in lines:
            event: dict[str, Any] = json.loads(line)
            service: str = event["Actor"]["Attributes"]["com.docker.compose.service"]
            times.setdefault(service, {}).setdefault(event["Action"], event["timeNano"] / 1e9)
        for service in self.stack.services:
            seen: dict[str, float] = times.get(service, {})
            container_started: float | None = seen.get("start")
            healthy: float | None = seen.get("health_status: healthy")
            if container_started is None or healthy is None:
                measure.report(f"  {service}: start or healthy event not observed")
                continue
            measure.report(
                f"  {service}: container started at +{container_started - started_wall:.1f} s, "
                f"healthy at +{healthy - started_wall:.1f} s "
                f"({healthy - container_started:.1f} s after its start)"
            )


if __name__ == "__main__":
    unittest.main()
