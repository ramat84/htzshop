from __future__ import annotations

from typing import ClassVar

from regression import isolation


class RunscDevIsolationTest(isolation.DevIsolationScenarios):
    RUNTIME: ClassVar[str] = "runsc"


class RuncDevIsolationTest(isolation.DevIsolationScenarios):
    RUNTIME: ClassVar[str] = "runc"
