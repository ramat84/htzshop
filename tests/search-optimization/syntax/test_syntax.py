from pathlib import Path
import subprocess
import unittest

from support import ROOT


class SyntaxTests(unittest.TestCase):
    def test_optimizer_sources_parse(self) -> None:
        subprocess.run(["bash", "-n", str(ROOT / "scripts/optimize.sh")], check=True)
        for filename in ("optimize.py", "optimize_db.py"):
            with self.subTest(filename=filename):
                path: Path = ROOT / "scripts" / filename
                compile(path.read_bytes(), str(path), "exec")
