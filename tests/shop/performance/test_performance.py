from __future__ import annotations

import csv
import gzip
import tempfile
import unittest
from pathlib import Path
from time import perf_counter
from typing import Final
from urllib.parse import quote

from tests.shop.support import SRC_DIR, PhpServer, extract_initial_data, http_get

SAMPLES: Final[int] = 5
HOME_LIMIT_MS: Final[int] = 200
SEARCH_LIMIT_MS: Final[int] = 500
BUNDLE_LIMIT_BYTES: Final[int] = 150_000
CATALOG_ROWS: Final[int] = 1_000
QUERY: Final[str] = "טלפון חכם"


class ShopPerformanceTests(unittest.TestCase):
    def test_home_with_missing_catalog_responds_under_200_ms(self) -> None:
        measurements: list[float] = []
        with tempfile.TemporaryDirectory() as folder:
            missing_catalog: Path = Path(folder) / "missing.csv"
            with PhpServer({"HTZSHOP_CSV_PATH": str(missing_catalog)}) as server:
                for _ in range(SAMPLES):
                    started: float = perf_counter()
                    status, _, body = http_get(server.base_url + "/")
                    measurements.append((perf_counter() - started) * 1_000)
                    self.assertEqual(
                        status, 200, "Home should respond without a catalog"
                    )
                    self.assertEqual(extract_initial_data(body)["page"], "home")

        self.assert_response_budget("Home", measurements, HOME_LIMIT_MS)

    def test_search_with_1000_catalog_rows_responds_under_500_ms(self) -> None:
        measurements: list[float] = []
        with tempfile.TemporaryDirectory() as folder:
            catalog: Path = Path(folder) / "catalog.csv"
            with catalog.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow((
                    "id", "name", "brand", "category", "subcategory",
                    "description", "attributes", "image_url",
                ))
                for row in range(1, CATALOG_ROWS + 1):
                    name: str = QUERY if row == CATALOG_ROWS else f"{QUERY} {row}"
                    writer.writerow((
                        f"P{row:04d}", name, "Sample", "אלקטרוניקה",
                        "טלפונים", "תיאור המוצר", "צבע כחול", "",
                    ))

            with PhpServer({"HTZSHOP_CSV_PATH": str(catalog)}) as server:
                search_url: str = server.base_url + "/search/" + quote(QUERY)
                for _ in range(SAMPLES):
                    started: float = perf_counter()
                    status, _, body = http_get(search_url)
                    measurements.append((perf_counter() - started) * 1_000)
                    self.assertEqual(status, 200, "Search should return HTML results")
                    products = extract_initial_data(body)["products"]
                    self.assertEqual(
                        len(products), 24, "Search should return 24 matching products"
                    )
                    self.assertEqual(
                        products[0]["id"],
                        "P1000",
                        "The last row's exact match must rank ahead of partial matches",
                    )

        self.assert_response_budget(
            "Search (1,000 rows)", measurements, SEARCH_LIMIT_MS
        )

    def test_built_javascript_and_css_total_under_150_kb_gzipped(self) -> None:
        compressed_sizes: dict[str, int] = {}
        for filename in ("app.js", "app.css"):
            asset: Path = SRC_DIR / "public" / "assets" / filename
            self.assertTrue(
                asset.is_file(), f"Build the shop assets first. Missing {asset}"
            )
            content: bytes = asset.read_bytes()
            self.assertTrue(content, f"Built asset {filename} is empty")
            compressed_sizes[filename] = len(gzip.compress(content, mtime=0))

        total: int = sum(compressed_sizes.values())
        measured: str = f"Built bundle: {total:,} gzipped bytes ({compressed_sizes})"
        print(measured)
        self.assertLess(total, BUNDLE_LIMIT_BYTES, measured)

    def assert_response_budget(self, route: str, times: list[float], limit: int) -> None:
        samples: str = ", ".join(f"{elapsed:.1f}" for elapsed in times)
        measured: str = f"{route} local HTTP response times: {samples} ms"
        print(measured)
        self.assertLess(max(times), limit, measured)


if __name__ == "__main__":
    unittest.main()
