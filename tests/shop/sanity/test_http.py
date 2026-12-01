import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from tests.shop.support import PhpServer, extract_initial_data, http_get


class ShopHttpTest(unittest.TestCase):
    def test_home_and_assets_under_custom_base_path(self):
        with PhpServer({"HTZSHOP_BASE_PATH": "/shop"}) as server:
            status, headers, body = http_get(server.base_url + "/shop/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers["content-type"])
            self.assertIn('<html lang="he" dir="rtl">', body)
            self.assertIn("נדרש JavaScript להפעלת האתר", body)
            self.assertEqual(extract_initial_data(body)["products"], [])

            for asset, mime in (("app.js", "javascript"), ("app.css", "text/css")):
                with self.subTest(asset=asset):
                    status, headers, payload = http_get(server.base_url + "/shop/assets/" + asset)
                    self.assertEqual(status, 200)
                    self.assertIn(mime, headers["content-type"])
                    self.assertTrue(payload)

    def test_search_embeds_normalized_query_as_json(self):
        with PhpServer() as server:
            for query in ("  מחשב  ", "  Samsung  ", '  א / ? # % . " < >  ', "א" * 201):
                with self.subTest(query=query):
                    status, headers, body = http_get(server.base_url + "/search/" + quote(query, safe=""))
                    self.assertEqual(status, 200)
                    self.assertIn("text/html", headers["content-type"])
                    data = extract_initial_data(body)
                    self.assertEqual(data["query"], query.strip()[:200])
                    self.assertEqual(data["page"], "search")
                    self.assertIsInstance(data["products"], list)
                    embedded = re.search(r'<script id="initial-data"[^>]*>(.*?)</script>', body).group(1)
                    self.assertNotIn("<", embedded)

    def test_empty_search_redirects_to_mount_root(self):
        with PhpServer({"HTZSHOP_BASE_PATH": "/shop"}) as server:
            for route in ("/search/", "/search/%20"):
                with self.subTest(route=route):
                    status, headers, _ = http_get(server.base_url + "/shop" + route)
                    self.assertEqual(status, 302)
                    self.assertEqual(headers["location"], "/shop/")

    def test_nonpublic_addresses_return_html_404(self):
        with PhpServer() as server:
            for route in ("/missing", "/api/products", "/src/catalog/CsvCatalogSource.php",
                          "/.env.example", "/migration/catalog_no_prices.csv"):
                with self.subTest(route=route):
                    status, headers, body = http_get(server.base_url + route)
                    self.assertEqual(status, 404)
                    self.assertIn("text/html", headers["content-type"])
                    self.assertEqual(extract_initial_data(body)["page"], "not_found")

    def test_invalid_catalog_returns_generic_503(self):
        with tempfile.TemporaryDirectory() as directory:
            malformed = Path(directory) / "bad-header.csv"
            malformed.write_text("invalid,header\n", encoding="utf-8")
            for catalog in (Path(directory) / "missing.csv", malformed):
                with self.subTest(catalog=catalog), PhpServer({"HTZSHOP_CSV_PATH": str(catalog)}) as server:
                    status, _, body = http_get(server.base_url + "/search/Samsung")
                    self.assertEqual(status, 503)
                    self.assertEqual(extract_initial_data(body)["page"], "error")
                    self.assertNotIn(directory, body)
                    self.assertNotIn("Stack trace", body)
