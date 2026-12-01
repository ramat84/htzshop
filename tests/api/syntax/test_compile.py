import tokenize
import unittest
from pathlib import Path


class SourceSyntaxTests(unittest.TestCase):
    def test_product_api_sources_compile_without_bytecode_output(self) -> None:
        root: Path = Path(__file__).resolve().parents[3]
        sources: list[Path] = sorted((root / "src/product_api").glob("*.py"))
        self.assertIn("app.py", {source.name for source in sources})
        for source in sources:
            with self.subTest(source=source.name):
                with tokenize.open(source) as stream:
                    self.assertIsNotNone(compile(stream.read(), str(source), "exec"))
