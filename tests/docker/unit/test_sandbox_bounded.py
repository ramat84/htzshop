from __future__ import annotations

import os
import re
import signal
import subprocess
import unittest
from typing import Final

from unit.harness import wait_until
from unit.sandbox_case import SCRIPT, BoundedCallTestCase

CALLS: Final[dict[str, tuple[str, str]]] = {
    "ls": ("ls -q", r"sbx did not answer within 30 s"),
    "info": ("docker info", r"error: the engine inside the sandbox was not ready after 120 s"),
    "engine version": ("version --format", r"Docker Engine 28\.0 or later"),
    "compose version": ("compose version --short", r"Compose 2\.33\.1 or later"),
}
MODES: Final[tuple[str, ...]] = ("single", "descendant", "ignore_term")
PIDS_EXPECTED: Final[dict[str, int]] = {"single": 1, "descendant": 2, "ignore_term": 2}


class DocumentedBoundTests(BoundedCallTestCase):
    def test_unmodified_script_contains_the_documented_bounds(self) -> None:
        text: str = (self.workspace.repository / "scripts" / SCRIPT).read_text()

        self.assertEqual(1, len(re.findall(r"bounded 30 sbx --no-input ls -q", text)))
        self.assertEqual(2, len(re.findall(r"bounded 15 sbx --no-input exec", text)))
        self.assertIn("SECONDS + 120", text)
        self.assertIn("left < 5 ? left : 5", text)
        self.assertIn("120 s", text)


class StalledCallTests(BoundedCallTestCase):
    def test_call_that_never_returns_ends_with_the_documented_status_and_message(self) -> None:
        for name, (match, message) in CALLS.items():
            for mode in MODES:
                with self.subTest(call=name, mode=mode):
                    self.workspace = self.new_workspace()
                    self.workspace.install_sandbox()
                    self.workspace.write_secret()
                    self.shorten_bounds()
                    self.stall(match, mode)

                    result, elapsed = self.run_limited()

                    self.assert_status(result, 3)
                    self.assertRegex(result.stderr, message)
                    self.assertLess(elapsed, self.SLACK, "expected the bound to end the call")
                    self.assert_no_survivors()
                    self.assert_not_started()
                    self.assertNotIn("rm", self.sbx_verbs())

    def test_stalled_listing_is_reported_as_a_missing_item(self) -> None:
        self.shorten_bounds()
        self.stall("ls -q", "single")

        result, _ = self.run_limited()

        self.assertIn(
            "missing: gVisor runtime runsc on the Docker engine", result.stderr.splitlines()
        )
        self.assertRegex(
            result.stderr, r"(?m)^missing: .*sbx did not answer within 30 s.*sbx login"
        )
        self.assertEqual(["ls"], self.sbx_verbs())

    def test_command_that_exits_while_a_descendant_holds_the_output_is_not_waited_for(self) -> None:
        for name, (match, _) in CALLS.items():
            with self.subTest(call=name):
                self.workspace = self.new_workspace()
                self.workspace.install_sandbox()
                self.workspace.write_secret()
                self.shorten_bounds()
                self.stall(match, "exit_with_descendant")

                result, elapsed = self.run_limited()

                self.assert_status(result, 0)
                self.assertLess(elapsed, self.SLACK)
                self.assertTrue(self.recorded(), "expected a descendant to have been started")
                self.assert_no_survivors()
                self.inner_up()

    def test_status_and_output_of_a_finished_call_are_passed_through(self) -> None:
        self.shorten_bounds()
        self.workspace.configure(
            sbx={"failures": [{"match": "ls -q", "message": "denied by policy", "status": 7}]}
        )

        result, _ = self.run_limited()

        self.assert_status(result, 3)
        self.assertRegex(result.stderr, r"(?m)^missing: .*denied by policy")
        self.assertNotIn("did not answer", result.stderr)


class SignalTests(BoundedCallTestCase):
    def stalled_start(self, match: str, mode: str) -> subprocess.Popen[str]:
        self.shorten_bounds()
        self.stall(match, mode)
        process: subprocess.Popen[str] = self.workspace.start_process(
            [self.workspace.repository / "scripts" / SCRIPT]
        )
        self.addCleanup(process.communicate)
        self.addCleanup(self.terminate_group, process)
        wait_until(lambda: len(self.recorded()) >= PIDS_EXPECTED.get(mode, 2), "stalled call")
        return process

    def terminate_group(self, process: subprocess.Popen[str]) -> None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def assert_ended_cleanly(self, process: subprocess.Popen[str]) -> None:
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.fail("expected the script to end after the signal")
        self.assert_no_survivors()
        self.assert_not_started()

    def test_interrupt_and_terminate_of_the_whole_script_group_end_stalled_calls(self) -> None:
        for match in ("ls -q", "docker info"):
            for mode in ("descendant", "ignore_term"):
                for number in (signal.SIGINT, signal.SIGTERM):
                    with self.subTest(match=match, mode=mode, signal=number.name):
                        self.workspace = self.new_workspace()
                        self.workspace.install_sandbox()
                        self.workspace.write_secret()
                        process: subprocess.Popen[str] = self.stalled_start(match, mode)

                        os.killpg(process.pid, number)

                        self.assert_ended_cleanly(process)

    def test_signal_to_the_script_process_alone_ends_stalled_calls(self) -> None:
        for match in ("ls -q", "docker info"):
            with self.subTest(match=match):
                self.workspace = self.new_workspace()
                self.workspace.install_sandbox()
                self.workspace.write_secret()
                process: subprocess.Popen[str] = self.stalled_start(match, "descendant")

                process.send_signal(signal.SIGTERM)

                self.assert_ended_cleanly(process)

    def test_killed_script_does_not_leave_the_listing_call_behind(self) -> None:
        process: subprocess.Popen[str] = self.stalled_start("ls -q", "descendant")

        process.send_signal(signal.SIGKILL)

        self.assert_ended_cleanly(process)


if __name__ == "__main__":
    unittest.main()
