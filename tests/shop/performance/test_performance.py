from __future__ import annotations

import gzip
import unittest
from pathlib import Path
from time import perf_counter
from typing import Final
from urllib.parse import quote

from tests.shop.support import (
    SRC_DIR,
    AgentServer,
    PhpServer,
    agent_reply,
    extract_initial_data,
    free_port,
    http_get,
)

SAMPLES: Final[int] = 5
HOME_LIMIT_MS: Final[int] = 200
SEARCH_LIMIT_MS: Final[int] = 500
BUNDLE_LIMIT_BYTES: Final[int] = 150_000
QUERY: Final[str] = "טלפון חכם"


class ShopPerformanceTests(unittest.TestCase):
    def test_home_with_unavailable_agent_responds_under_200_ms(self) -> None:
        measurements: list[float] = []
        with PhpServer({"LLM_API_BASE_URL": f"http://127.0.0.1:{free_port()}"}) as server:
            for _ in range(SAMPLES):
                started: float = perf_counter()
                status, _, body = http_get(server.base_url + "/")
                measurements.append((perf_counter() - started) * 1_000)
                self.assertEqual(status, 200, "Home should respond without an upstream")
                self.assertEqual(extract_initial_data(body)["page"], "home")

        self.assert_response_budget("Home", measurements, HOME_LIMIT_MS)

    def test_search_with_24_agent_results_responds_under_500_ms(self) -> None:
        measurements: list[float] = []
        products = [
            {"id": row, "name": f"{QUERY} {row}", "price": row, "image_url": ""}
            for row in range(24, 0, -1)
        ]
        with (
            AgentServer(agent_reply(products)) as agent,
            PhpServer({"LLM_API_BASE_URL": agent.url}) as server,
        ):
            search_url = server.base_url + "/search/" + quote(QUERY)
            for _ in range(SAMPLES):
                started: float = perf_counter()
                status, _, body = http_get(search_url)
                measurements.append((perf_counter() - started) * 1_000)
                self.assertEqual(status, 200, "Search should return HTML results")
                result_ids = [product["id"] for product in extract_initial_data(body)["products"]]
                self.assertEqual(result_ids, [str(product["id"]) for product in products])

        self.assert_response_budget("Search (24 agent results)", measurements, SEARCH_LIMIT_MS)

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
