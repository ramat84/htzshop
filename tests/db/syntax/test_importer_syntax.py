import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class ImporterSyntaxTests(unittest.TestCase):
    def test_host_python_source_compiles(self) -> None:
        path = ROOT / "scripts/csv_importer.py"
        compile(path.read_bytes(), str(path), "exec")

    def test_shell_entry_points_parse(self) -> None:
        for interpreter, path in (
            ("bash", "scripts/csv_importer.sh"),
            ("sh", "scripts/csv_importer_client.sh"),
        ):
            with self.subTest(path=path):
                result = subprocess.run(
                    [interpreter, "-n", path], cwd=ROOT, text=True, capture_output=True
                )
                self.assertEqual(result.returncode, 0, result.stderr)
