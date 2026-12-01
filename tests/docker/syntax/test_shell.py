from __future__ import annotations

import re
import stat
import subprocess
import unittest
from pathlib import Path
from typing import Final

import support
from syntax import helpers

STRICT_MODE: Final[dict[str, str]] = {"sh": "set -eu", "bash": "set -euo pipefail"}
SHEBANGS: Final[dict[str, tuple[str, ...]]] = {
    "sh": ("#!/bin/sh",),
    "bash": ("#!/usr/bin/env bash", "#!/bin/bash"),
}
STRICT_MODE_SCRIPTS: Final[tuple[str, ...]] = (
    "docker/db/entrypoint",
    "docker/llm-api/entrypoint",
    "docker/web/entrypoint",
    "scripts/create-secrets.sh",
    "scripts/start-sandbox.sh",
    "scripts/start.sh",
)
EMBEDDED_SNIPPET: Final[re.Pattern[str]] = re.compile(r"\bsh -e?c(?:\s|\\\n)+'([^']*)'")
SNIPPET_OPENING: Final[re.Pattern[str]] = re.compile(r"\bsh -e?c\b")


def embedded_snippets() -> list[tuple[str, int, str]]:
    snippets: list[tuple[str, int, str]] = []
    script: str
    for script in helpers.SHELL_SCRIPTS:
        text: str = helpers.read(script)
        match: re.Match[str]
        for match in EMBEDDED_SNIPPET.finditer(text):
            line: int = text.count("\n", 0, match.start()) + 1
            snippets.append((script, line, match.group(1)))
    return snippets


class ShellScriptFileTest(unittest.TestCase):
    def test_script_inventory_matches_every_shell_file_of_the_task(self) -> None:
        present: set[str] = {
            name
            for name in helpers.files_under("docker")
            if helpers.read(name).splitlines()[0] in {line for choices in SHEBANGS.values() for line in choices}
        }
        expected: set[str] = {name for name in helpers.SHELL_SCRIPTS if name.startswith("docker/")}
        self.assertEqual(expected, present, "expected exactly the designed scripts under docker/")
        missing: list[str] = [
            name for name in helpers.SHELL_SCRIPTS if not (helpers.REPOSITORY / name).is_file()
        ]
        self.assertEqual([], missing, "expected every designed script to exist")

    def test_each_script_starts_with_the_shebang_of_its_language(self) -> None:
        script: str
        language: str
        for script, language in helpers.SHELL_SCRIPTS.items():
            with self.subTest(script=script):
                first_line: str = helpers.read(script).split("\n", 1)[0]
                self.assertIn(first_line, SHEBANGS[language])

    def test_each_script_is_executable_for_everyone_on_disk(self) -> None:
        script: str
        for script in helpers.SHELL_SCRIPTS:
            with self.subTest(script=script):
                mode: int = stat.S_IMODE((helpers.REPOSITORY / script).stat().st_mode)
                self.assertEqual(
                    0o111, mode & 0o111, f"expected {script} to be executable, mode {mode:o}"
                )

    def test_each_tracked_script_is_executable_in_git(self) -> None:
        if not (helpers.REPOSITORY / ".git").exists():
            self.skipTest("not a Git checkout, so there is no Git file mode to check")
        listed: subprocess.CompletedProcess[str] = support.run(
            ["git", "ls-files", "--stage", "--", *helpers.SHELL_SCRIPTS], check=True
        )
        line: str
        for line in listed.stdout.splitlines():
            with self.subTest(entry=line):
                self.assertTrue(
                    line.startswith("100755 "), f"expected Git mode 100755, got {line}"
                )

    def test_each_script_has_unix_line_endings_no_bom_and_a_final_newline(self) -> None:
        script: str
        for script in helpers.SHELL_SCRIPTS:
            with self.subTest(script=script):
                content: bytes = (helpers.REPOSITORY / script).read_bytes()
                self.assertNotIn(b"\r", content, "expected no carriage return")
                self.assertTrue(content.startswith(b"#!"), "expected no byte order mark")
                self.assertTrue(content.endswith(b"\n"), "expected a final newline")

    def test_each_script_carries_no_explanatory_comment(self) -> None:
        script: str
        for script in helpers.SHELL_SCRIPTS:
            with self.subTest(script=script):
                comments: list[str] = [
                    line
                    for line in helpers.read(script).splitlines()[1:]
                    if line.lstrip().startswith("#")
                ]
                self.assertEqual([], comments)

    def test_each_script_with_a_designed_strict_mode_enables_it_first(self) -> None:
        script: str
        for script in STRICT_MODE_SCRIPTS:
            with self.subTest(script=script):
                commands: list[str] = [
                    line for line in helpers.read(script).splitlines()[1:] if line.strip()
                ]
                expected = STRICT_MODE[helpers.SHELL_SCRIPTS[script]]
                self.assertEqual(expected, next(command for command in commands if command != "set +x"))


class ShellSyntaxTest(unittest.TestCase):
    def assert_parses(self, interpreter: list[str], target: Path | str) -> None:
        result: subprocess.CompletedProcess[str] = support.run(
            [*interpreter, str(target)], timeout=30
        )
        self.assertEqual(
            (0, ""),
            (result.returncode, result.stderr),
            f"expected {' '.join(interpreter)} to accept {target} without any message",
        )

    def test_each_script_parses_with_the_host_interpreter(self) -> None:
        script: str
        language: str
        for script, language in helpers.SHELL_SCRIPTS.items():
            with self.subTest(script=script):
                self.assert_parses([language, "-n"], helpers.REPOSITORY / script)

    def test_each_posix_script_parses_in_bash_posix_mode(self) -> None:
        script: str
        language: str
        for script, language in helpers.SHELL_SCRIPTS.items():
            if language != "sh":
                continue
            with self.subTest(script=script):
                self.assert_parses(["bash", "--posix", "-n"], helpers.REPOSITORY / script)

    def test_every_inline_sh_snippet_is_extracted_for_checking(self) -> None:
        openings: int = sum(
            len(SNIPPET_OPENING.findall(helpers.read(script))) for script in helpers.SHELL_SCRIPTS
        )
        self.assertGreater(openings, 0, "expected inline snippets in the sandbox script")
        self.assertEqual(
            openings,
            len(embedded_snippets()),
            "expected every 'sh -c' to carry a single-quoted snippet that can be checked",
        )

    def test_each_inline_sh_snippet_parses_with_the_host_sh(self) -> None:
        script: str
        line: int
        snippet: str
        for script, line, snippet in embedded_snippets():
            with self.subTest(script=script, line=line):
                result: subprocess.CompletedProcess[str] = support.run(
                    ["sh", "-n", "-c", snippet], timeout=30
                )
                self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_script_paths_called_by_scripts_exist(self) -> None:
        script: str
        for script in ("scripts/start.sh", "scripts/start-sandbox.sh"):
            referenced: list[str] = re.findall(
                r"(?:scripts|docker)/[\w./-]*\.(?:sh|env)\b", helpers.read(script)
            )
            with self.subTest(script=script):
                self.assertTrue(referenced, "expected the script to reference project files")
                missing: list[str] = [
                    path for path in referenced if not (helpers.REPOSITORY / path).is_file()
                ]
                legacy_probe = "docker/llm-api/mode-default.env"
                self.assertEqual([], [path for path in missing if path != legacy_probe])
                if legacy_probe in missing:
                    self.assertIn(f'[ -f {legacy_probe} ]', helpers.read(script))
