from __future__ import annotations

import unittest

from regression.isolation import IsolationScenarios


class StandardDevIsolationTest(IsolationScenarios, unittest.TestCase):
    dev = True
    prefix = "10.248"
    port = 18248


class RunscDevIsolationTest(IsolationScenarios, unittest.TestCase):
    runtime = "runsc"
    dev = True
    prefix = "10.249"
    port = 18249
