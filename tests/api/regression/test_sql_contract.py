import re
import unittest
from pathlib import Path


class SqlContractTests(unittest.TestCase):
    def test_documented_statements_use_fixed_text_and_bound_parameters(self) -> None:
        root: Path = Path(__file__).resolve().parents[3]
        reference: str = (root / "docs/code/api.md").read_text(encoding="utf-8")
        approved: str = (root / "docs/plans/llm/design/api.md").read_text(
            encoding="utf-8"
        )
        pattern: str = r"```sql\n(.*?)\n```"
        statements: list[str] = re.findall(pattern, reference, re.DOTALL)
        self.assertEqual(len(statements), 2)
        self.assertEqual(statements, re.findall(pattern, approved, re.DOTALL))
        for statement in statements:
            self.assertTrue(statement.startswith("SELECT id, name, price, image_url\n"))
        self.assertEqual([statement.count("?") for statement in statements], [1, 3])
        self.assertIn("MATCH(name) AGAINST (? IN NATURAL LANGUAGE MODE)", statements[1])
        self.assertIn("Bind `(limit,)`", reference)
        self.assertIn("Bind `(filtered_query, filtered_query, limit)`", reference)
