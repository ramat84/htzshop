from __future__ import annotations

import os
import sys
from typing import Final

import support

PROJECT: Final[str] = "htzt-performance"
SUBNET_PREFIX: Final[str] = "10.244"
WEB_PORT: Final[int] = 18244
STARTUP_BOUND_SECONDS: Final[float] = 600.0
RESTART_BOUND_SECONDS: Final[float] = 90.0


def report(line: str) -> None:
    print(f"[performance] {line}", file=sys.stderr, flush=True)


def report_host() -> None:
    engine: str = support.run(
        [
            "docker", "info", "--format",
            "{{.ServerVersion}}, {{.NCPU}} CPUs, {{.MemTotal}} bytes RAM",
        ],
        check=True,
    ).stdout.strip()
    load: tuple[float, float, float] = os.getloadavg()
    report(f"engine {engine}; test host load average {load[0]:.1f} {load[1]:.1f} {load[2]:.1f}")
