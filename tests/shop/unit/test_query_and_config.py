from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from tests.shop.support import clean_env, run_cmd


QUERY: str = r"""
require 'src/routing/QueryNormalizer.php';
use Ramat\Htzshop\Routing\QueryNormalizer;
echo json_encode(QueryNormalizer::normalize($argv[1]), JSON_THROW_ON_ERROR);
"""

CONFIG: str = r"""
require 'src/catalog/CatalogReadException.php';
require 'src/config/ShopConfig.php';
use Ramat\Htzshop\Catalog\CatalogReadException;
use Ramat\Htzshop\Config\ShopConfig;
try {
    $config = ShopConfig::fromEnvironment($argv[1]);
    $result = [$config->getBasePath(), $config->getCsvPath(), $config->getCatalogSource()];
} catch (CatalogReadException $exception) {
    $result = ['catalog_read_error'];
}
echo json_encode($result, JSON_THROW_ON_ERROR);
"""


class QueryNormalizerTests(unittest.TestCase):
    def test_normalize_preserves_non_whitespace_and_enforces_unicode_limit(self) -> None:
        mixed_text: str = """אבג English / ? # % . " < > & ' +"""
        cases: tuple[tuple[str, str, str], ...] = (
            ("empty", "", ""),
            ("only whitespace", " \t\u00a0\u2003\n", ""),
            ("mixed whitespace", "\u2003אבג\u0085\t\n  English\u00a0", "אבג English"),
            ("punctuation", mixed_text, mixed_text),
            ("exactly 200 Unicode characters", "🛒" * 199 + "א", "🛒" * 199 + "א"),
            ("201 Unicode characters", "🛒" * 199 + "אב", "🛒" * 199 + "א"),
            ("space at cut boundary", "א" * 199 + " B", "א" * 199),
        )
        for label, raw, expected in cases:
            with self.subTest(case=label):
                result = run_cmd(["php", "-r", QUERY, "--", raw])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_split_words_yields_a_list_of_mixed_language_tokens(self) -> None:
        script: str = r"""
        require 'src/routing/QueryNormalizer.php';
        use Ramat\Htzshop\Routing\QueryNormalizer;
        echo json_encode(QueryNormalizer::splitWords($argv[1]), JSON_THROW_ON_ERROR);
        """
        for query, expected in [("מטחנת Coffee 2.0", ["מטחנת", "Coffee", "2.0"]), ("", [])]:
            with self.subTest(query=query):
                result = run_cmd(["php", "-r", script, "--", query])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)


class ShopConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root: Path = Path(scratch.name)
        (self.root / "src").mkdir()

    def config(self, overrides: Mapping[str, str] | None = None) -> list[str]:
        result = run_cmd(["php", "-r", CONFIG, "--", str(self.root)], env=clean_env(overrides))
        self.assertEqual(result.returncode, 0, result.stderr)
        return cast(list[str], json.loads(result.stdout))

    def test_no_settings_yields_root_mount_and_migration_catalog(self) -> None:
        self.assertEqual(self.config(), ["", str(self.root / "migration/catalog_no_prices.csv"), "csv"])

    def test_dotenv_settings_resolve_the_base_path_and_relative_csv(self) -> None:
        (self.root / "src/.env").write_text(
            'HTZSHOP_BASE_PATH="nested/shop/"\nHTZSHOP_CSV_PATH="data/catalog.csv"\n'
            'HTZSHOP_CATALOG_SOURCE="db"\n',
            encoding="utf-8",
        )
        self.assertEqual(self.config(), ["/nested/shop", str(self.root / "data/catalog.csv"), "db"])

    def test_environment_settings_override_dotenv(self) -> None:
        (self.root / "src/.env").write_text(
            "HTZSHOP_BASE_PATH=/old\nHTZSHOP_CSV_PATH=old.csv\nHTZSHOP_CATALOG_SOURCE=db\n",
            encoding="utf-8",
        )
        path: str = str(self.root / "new.csv")
        self.assertEqual(
            self.config(
                {
                    "HTZSHOP_BASE_PATH": "/",
                    "HTZSHOP_CSV_PATH": path,
                    "HTZSHOP_CATALOG_SOURCE": "csv",
                }
            ),
            ["", path, "csv"],
        )

    def test_unknown_driver_raises_catalog_read_exception(self) -> None:
        self.assertEqual(
            self.config({"HTZSHOP_CATALOG_SOURCE": "unknown"}),
            ["catalog_read_error"],
        )
