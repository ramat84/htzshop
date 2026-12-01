from __future__ import annotations

import re
import stat
import subprocess
import unittest
from pathlib import Path
from typing import Final

from unit.harness import SECRET_NAME, Workspace, WorkspaceTestCase

SCRIPT: Final[str] = "create-secrets.sh"
SECRET_PATTERN: Final[re.Pattern[bytes]] = re.compile(rb"\A[0-9a-f]{64}\Z")


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


class CreateSecretsTestCase(WorkspaceTestCase):
    def create(
        self,
        environment: dict[str, str] | None = None,
        directory: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.workspace.script(SCRIPT, environment=environment, directory=directory)

    def assert_valid_secret(self, directory: Path) -> bytes:
        secret_file: Path = directory / SECRET_NAME
        self.assertTrue(secret_file.is_file(), f"expected a secret file at {secret_file}")
        content: bytes = secret_file.read_bytes()
        self.assertIsNotNone(
            SECRET_PATTERN.match(content),
            f"expected 64 hex characters without newline, got {len(content)} bytes",
        )
        self.assertEqual(0o700, mode(directory), "expected directory mode 0700")
        self.assertEqual(0o444, mode(secret_file), "expected secret file mode 0444")
        return content


class FirstRunTests(CreateSecretsTestCase):
    def test_default_directory_receives_secret_with_documented_modes(self) -> None:
        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assert_valid_secret(self.workspace.repository / "secrets")
        self.assertEqual(
            [SECRET_NAME],
            [path.name for path in (self.workspace.repository / "secrets").iterdir()],
        )

    def test_output_names_path_and_creation_but_never_value(self) -> None:
        result: subprocess.CompletedProcess[str] = self.create()

        directory: Path = self.workspace.repository / "secrets"
        value: str = (directory / SECRET_NAME).read_text()
        self.assertIn(str(directory / SECRET_NAME), result.stdout)
        self.assertIn("created", result.stdout)
        self.assertNotIn(value, result.stdout + result.stderr)
        self.assertNotIn(value[:16], result.stdout + result.stderr)

    def test_empty_secrets_dir_variable_uses_default_directory(self) -> None:
        result: subprocess.CompletedProcess[str] = self.create({"SECRETS_DIR": ""})

        self.assert_status(result, 0)
        self.assert_valid_secret(self.workspace.repository / "secrets")

    def test_absolute_secrets_dir_with_missing_parents_is_used(self) -> None:
        directory: Path = self.workspace.root / "far" / "away" / "keys"

        result: subprocess.CompletedProcess[str] = self.create(
            {"SECRETS_DIR": str(directory)}
        )

        self.assert_status(result, 0)
        self.assert_valid_secret(directory)
        self.assertFalse((self.workspace.repository / "secrets").exists())

    def test_relative_secrets_dir_is_relative_to_repository_root(self) -> None:
        result: subprocess.CompletedProcess[str] = self.create(
            {"SECRETS_DIR": "local/keys"}, directory=self.workspace.home
        )

        self.assert_status(result, 0)
        self.assert_valid_secret(self.workspace.repository / "local" / "keys")
        self.assertFalse((self.workspace.home / "local").exists())

    def test_run_from_other_directory_writes_into_repository(self) -> None:
        result: subprocess.CompletedProcess[str] = self.create(directory=self.workspace.home)

        self.assert_status(result, 0)
        self.assert_valid_secret(self.workspace.repository / "secrets")
        self.assertEqual([], list(self.workspace.home.iterdir()))

    def test_dotenv_secrets_dir_is_not_read(self) -> None:
        self.workspace.write_file(".env", "SECRETS_DIR=./from-dotenv\n")

        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assert_valid_secret(self.workspace.repository / "secrets")
        self.assertFalse((self.workspace.repository / "from-dotenv").exists())

    def test_hostile_directory_names_are_taken_literally(self) -> None:
        names: tuple[str, ...] = (
            "with space",
            "-rf",
            "$(touch pwned)",
            "semi;touch pwned",
            "quote'\"s",
            "star*",
            "סודות-secrets",
        )
        for name in names:
            with self.subTest(name=name):
                result: subprocess.CompletedProcess[str] = self.create({"SECRETS_DIR": name})

                self.assert_status(result, 0)
                self.assert_valid_secret(self.workspace.repository / name)
                self.assertFalse((self.workspace.repository / "pwned").exists())

    def test_restrictive_and_open_umask_give_same_modes(self) -> None:
        for mask in ("000", "022", "277"):
            with self.subTest(umask=mask):
                workspace: Workspace = self.new_workspace()

                result: subprocess.CompletedProcess[str] = workspace.run(
                    [
                        workspace.tools / "bash",
                        "-c",
                        'umask "$1"; exec scripts/create-secrets.sh',
                        "bash",
                        mask,
                    ]
                )

                self.assert_status(result, 0)
                self.assert_valid_secret(workspace.repository / "secrets")

    def test_separate_directories_receive_different_secrets(self) -> None:
        values: set[bytes] = set()
        for number in range(5):
            self.create({"SECRETS_DIR": f"keys-{number}"})
            values.add((self.workspace.repository / f"keys-{number}" / SECRET_NAME).read_bytes())

        self.assertEqual(5, len(values), "expected five different secrets")

    def test_existing_open_directory_is_closed_to_0700(self) -> None:
        directory: Path = self.workspace.repository / "secrets"
        directory.mkdir()
        directory.chmod(0o755)

        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assert_valid_secret(directory)


class ExistingSecretTests(CreateSecretsTestCase):
    def test_second_run_changes_nothing_and_says_so(self) -> None:
        self.create()
        secret_file: Path = self.workspace.repository / "secrets" / SECRET_NAME
        content: bytes = secret_file.read_bytes()
        modified: int = secret_file.stat().st_mtime_ns

        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assertEqual(content, secret_file.read_bytes())
        self.assertEqual(modified, secret_file.stat().st_mtime_ns)
        self.assertEqual(0o444, mode(secret_file))
        self.assertIn(str(secret_file), result.stdout)
        self.assertIn("not changed", result.stdout)
        self.assertNotIn(content.decode(), result.stdout + result.stderr)

    def test_existing_files_are_never_overwritten(self) -> None:
        for label, content in (("empty", ""), ("short", "x"), ("newline", "own value\n")):
            with self.subTest(content=label):
                workspace: Workspace = self.new_workspace()
                workspace.write_secret(content=content)

                result: subprocess.CompletedProcess[str] = workspace.script(SCRIPT)

                self.assert_status(result, 0)
                self.assertEqual(
                    content, (workspace.repository / "secrets" / SECRET_NAME).read_text()
                )

    def test_dangling_symlink_is_neither_followed_nor_replaced(self) -> None:
        directory: Path = self.workspace.repository / "secrets"
        directory.mkdir()
        target: Path = self.workspace.root / "elsewhere"
        (directory / SECRET_NAME).symlink_to(target)

        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assertFalse(target.exists(), "expected nothing written through the symlink")
        self.assertTrue((directory / SECRET_NAME).is_symlink())

    def test_symlink_to_existing_file_leaves_target_unchanged(self) -> None:
        directory: Path = self.workspace.repository / "secrets"
        directory.mkdir()
        target: Path = self.workspace.write_file("target", "original")
        target.chmod(0o600)
        (directory / SECRET_NAME).symlink_to(target)

        result: subprocess.CompletedProcess[str] = self.create()

        self.assert_status(result, 0)
        self.assertEqual("original", target.read_text())
        self.assertEqual(0o600, mode(target))

    def test_secrets_dir_naming_a_file_fails_without_touching_it(self) -> None:
        file: Path = self.workspace.write_file("plain-file", "keep")

        result: subprocess.CompletedProcess[str] = self.create({"SECRETS_DIR": str(file)})

        self.assertNotEqual(0, result.returncode, "expected a failure for a file as directory")
        self.assertEqual("keep", file.read_text())

    def test_concurrent_runs_leave_one_intact_secret(self) -> None:
        processes: list[subprocess.Popen[str]] = [
            self.workspace.start_process([self.workspace.repository / "scripts" / SCRIPT])
            for _ in range(20)
        ]

        outputs: list[str] = [process.communicate(timeout=60)[0] for process in processes]

        content: bytes = self.assert_valid_secret(self.workspace.repository / "secrets")
        created: list[str] = [text for text in outputs if text.startswith("created")]
        self.assertEqual(1, len(created), f"expected exactly one creator, got {outputs}")
        self.assertNotIn(content.decode(), "".join(outputs))


if __name__ == "__main__":
    unittest.main()
