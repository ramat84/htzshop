import re
import unittest
from urllib.parse import quote

from tests.shop.support import (
    AgentReply,
    AgentServer,
    PhpServer,
    agent_reply,
    extract_initial_data,
    free_port,
    http_get,
)


class ShopHttpTest(unittest.TestCase):
    def test_home_and_assets_under_custom_base_path(self) -> None:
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

    def test_search_embeds_normalized_query_as_json(self) -> None:
        with (
            AgentServer(agent_reply([], 404)) as agent,
            PhpServer({"LLM_API_BASE_URL": agent.url}) as server,
        ):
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
                    self.assertEqual(agent.requests[-1][3], {"q": data["query"]})

    def test_empty_search_redirects_to_mount_root(self) -> None:
        with PhpServer({"HTZSHOP_BASE_PATH": "/shop"}) as server:
            for route in ("/search/", "/search/%20"):
                with self.subTest(route=route):
                    status, headers, _ = http_get(server.base_url + "/shop" + route)
                    self.assertEqual(status, 302)
                    self.assertEqual(headers["location"], "/shop/")

    def test_nonpublic_addresses_return_html_404(self) -> None:
        with PhpServer() as server:
            for route in ("/missing", "/api/products", "/src/catalog/HttpCatalogSource.php",
                          "/.env.example", "/migration/catalog_no_prices.csv"):
                with self.subTest(route=route):
                    status, headers, body = http_get(server.base_url + route)
                    self.assertEqual(status, 404)
                    self.assertIn("text/html", headers["content-type"])
                    self.assertEqual(extract_initial_data(body)["page"], "not_found")


    def test_unavailable_upstream_returns_generic_503(self) -> None:
        with PhpServer({"LLM_API_BASE_URL": f"http://127.0.0.1:{free_port()}"}) as server:
            self.assert_generic_search_error(server)

    def test_invalid_configuration_returns_generic_503(self) -> None:
        with PhpServer({"LLM_API_BASE_URL": "file:///private-fixture-path"}) as server:
            self.assert_generic_search_error(server)

    def test_malformed_upstream_response_returns_generic_503(self) -> None:
        reply = AgentReply(200, b"private-fixture-path")
        with AgentServer(reply) as agent, PhpServer({"LLM_API_BASE_URL": agent.url}) as server:
            self.assert_generic_search_error(server)

    def assert_generic_search_error(self, server: PhpServer) -> None:
        status, _, body = http_get(server.base_url + "/search/Samsung")
        self.assertEqual(status, 503)
        self.assertEqual(extract_initial_data(body)["page"], "error")
        self.assertNotIn("private-fixture-path", body)
        self.assertNotIn("Stack trace", body)
