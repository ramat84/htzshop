from __future__ import annotations

import csv
import json
import tempfile
import unittest
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TypedDict, cast

from tests.shop.support import CSV_PATH, run_cmd


HEADERS: tuple[str, ...] = ("id", "name", "brand", "category", "subcategory", "description", "attributes", "image_url")

SEARCH: str = r"""
require 'src/routing/QueryNormalizer.php';
require 'src/catalog/CatalogSource.php';
require 'src/catalog/CatalogReadException.php';
require 'src/catalog/CsvCatalogSource.php';
require 'src/catalog/DbCatalogSource.php';
use Ramat\Htzshop\Catalog\CatalogReadException;
use Ramat\Htzshop\Catalog\CatalogSource;
use Ramat\Htzshop\Catalog\CsvCatalogSource;
use Ramat\Htzshop\Catalog\DbCatalogSource;

function search(CatalogSource $source, string $query): array
{
    return $source->search($query);
}

$catalog = $argv[3] === 'csv' ? new CsvCatalogSource($argv[1]) : new DbCatalogSource();
try {
    $result = ['products' => search($catalog, $argv[2])];
} catch (CatalogReadException $exception) {
    $result = ['catalog_read_error' => true];
}
echo json_encode($result, JSON_THROW_ON_ERROR);
"""


class SearchResult(TypedDict, total=False):
    products: list[dict[str, str | int | float]]
    catalog_read_error: bool


def product(
    product_id: str,
    name: str,
    *,
    brand: str = "",
    category: str = "",
    subcategory: str = "",
    description: str = "",
    attributes: str = "",
    image_url: str = "",
) -> tuple[str, ...]:
    return product_id, name, brand, category, subcategory, description, attributes, image_url


class CatalogSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path: Path = Path(scratch.name) / "catalog.csv"

    def write_catalog(self, rows: Iterable[Sequence[str]], *, header: Sequence[str] = HEADERS) -> None:
        with self.path.open("w", encoding="utf-8", newline="") as fixture:
            writer = csv.writer(fixture)
            writer.writerow(header)
            writer.writerows(rows)

    def search(self, query: str, *, path: Path | None = None, driver: str = "csv") -> tuple[SearchResult, str]:
        result = run_cmd(["php", "-r", SEARCH, "--", str(path or self.path), query, driver])
        self.assertEqual(result.returncode, 0, result.stderr)
        return cast(SearchResult, json.loads(result.stdout)), result.stderr

    def test_migration_catalog_reads_bom_and_keeps_mixed_name(self) -> None:
        data, _ = self.search("מטהג אוויר חם Air Fryer XL", path=CSV_PATH)
        self.assertEqual(data["products"][0]["id"], "P0001")
        self.assertEqual(data["products"][0]["name"], "מטהג אוויר חם Air Fryer XL")
        self.assertNotIn("price", data["products"][0])

    def test_all_words_match_across_the_six_searchable_fields(self) -> None:
        expected: tuple[str, ...] = product(
            "P02",
            "Coffee מטחנת",
            brand="ÉLAN",
            category="מטבח",
            subcategory="Grinding",
            description='Includes "steel",\nwith instructions',
            attributes="Color: Red",
        )
        partial: tuple[str, ...] = ("P01", *expected[1:6], "", "https://example.invalid/Red")
        self.write_catalog([partial, expected])
        data, _ = self.search("coffee מטחנת élan מטבח grinding STEEL red")
        self.assertEqual([tuple(row[key] for key in HEADERS) for row in data["products"]], [expected])

    def test_exact_name_then_word_matches_then_other_fields_with_id_ties(self) -> None:
        self.write_catalog(
            [
                product("P01", "Manual grinder", category="Coffee"),
                product("P05", "Coffee Grinder Deluxe"),
                product("P04", "COFFEE GRINDER"),
                product("P03", "Grinder for Coffee"),
                product("P02", "Coffee Grinder"),
            ]
        )
        data, _ = self.search("coffee grinder")
        self.assertEqual([row["id"] for row in data["products"]], ["P02", "P04", "P03", "P05", "P01"])

    def test_result_limit_applies_after_ranking(self) -> None:
        rows: list[tuple[str, ...]] = [product(f"P{index:02}", "Coffee grinder") for index in range(30, 0, -1)]
        self.write_catalog(rows)
        data, _ = self.search("Coffee grinder")
        self.assertEqual([row["id"] for row in data["products"]], [f"P{i:02}" for i in range(1, 25)])

    def test_no_matching_word_returns_no_products(self) -> None:
        self.write_catalog([product("P01", "Coffee grinder")])
        data, _ = self.search("tea")
        self.assertEqual(data, {"products": []})

    def test_invalid_rows_are_skipped_and_logged(self) -> None:
        self.write_catalog(
            [
                product("", "Coffee"),
                product("P01", "  ", category="Coffee"),
                ("P02", "Coffee"),
                (*product("P03", "Coffee"), "unexpected"),
                product("P04", "Coffee"),
            ]
        )
        data, log = self.search("Coffee")
        self.assertEqual([row["id"] for row in data["products"]], ["P04"])
        for row in range(2, 6):
            with self.subTest(row=row):
                self.assertRegex(log, rf"(?i)row\s+{row}\b")
        self.assertNotIn("Coffee", log)

    def test_missing_csv_reports_catalog_read_error(self) -> None:
        data, log = self.search("Coffee")
        self.assertEqual(data, {"catalog_read_error": True})
        self.assertTrue(log.strip(), "A missing catalog should be logged")

    def test_unreadable_csv_reports_catalog_read_error(self) -> None:
        self.write_catalog([product("P01", "Coffee")])
        self.path.chmod(0)
        try:
            if self.path.stat().st_uid == 0:
                self.skipTest("Root can read a fixture without permission bits")
            data, log = self.search("Coffee")
            self.assertEqual(data, {"catalog_read_error": True})
            self.assertTrue(log.strip(), "An unreadable catalog should be logged")
        finally:
            self.path.chmod(0o600)

    def test_incorrect_header_reports_catalog_read_error(self) -> None:
        for header in ((), ("name", "id", *HEADERS[2:]), (*HEADERS, "cost")):
            with self.subTest(header=header):
                self.write_catalog([], header=header)
                data, log = self.search("Coffee")
                self.assertEqual(data, {"catalog_read_error": True})
                self.assertTrue(log.strip(), "An invalid catalog header should be logged")

    def test_optional_price_includes_zero_and_fraction_and_omits_invalid_values(self) -> None:
        cases: list[tuple[str, int | float | None]] = [
            ("", None), ("0", 0), ("699.90", 699.9), ("-1", None), ("1e309", None), ("abc", None)
        ]
        self.write_catalog(
            [(*product(f"P{i}", "Coffee"), price) for i, (price, _) in enumerate(cases)],
            header=(*HEADERS, "price"),
        )
        data, _ = self.search("Coffee")
        self.assertEqual(len(data["products"]), len(cases))
        for row, (raw_price, expected) in zip(data["products"], cases):
            with self.subTest(price=raw_price):
                if expected is None:
                    self.assertNotIn("price", row)
                else:
                    self.assertEqual(row["price"], expected)

    def test_image_urls_accept_only_valid_http_and_https_addresses(self) -> None:
        cases: tuple[tuple[str, str], ...] = (
            ("http://example.invalid/image.png", "http://example.invalid/image.png"),
            ("https://example.invalid/image.png", "https://example.invalid/image.png"),
            ("ftp://example.invalid/image.png", ""),
            ("file:///image.png", ""),
            ("//example.invalid/image.png", ""),
            ("https://", ""),
            ("", ""),
        )
        self.write_catalog([product(f"P{i}", "Coffee", image_url=url) for i, (url, _) in enumerate(cases)])
        data, _ = self.search("Coffee")
        self.assertEqual([row["image_url"] for row in data["products"]], [expected for _, expected in cases])

    def test_deferred_database_driver_uses_the_catalog_interface_and_reports_unavailable(self) -> None:
        data, _ = self.search("Coffee", driver="db")
        self.assertEqual(data, {"catalog_read_error": True})
