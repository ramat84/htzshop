import csv
import json
import os
from pathlib import Path
import subprocess
import re
import tempfile
import unittest
from urllib.parse import quote
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


class FinalizeStack(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if os.environ.get("FINALIZE_COMPOSE_TEST") != "1":
            raise unittest.SkipTest("Set FINALIZE_COMPOSE_TEST=1 to run the local Compose integration")
        workspace = tempfile.TemporaryDirectory(prefix="htz-finalize-")
        cls.addClassCleanup(workspace.cleanup)
        cls.directory = Path(workspace.name)
        cls.secrets = cls.directory / "secrets"
        cls.secrets.mkdir()
        cls.project = "htz-finalize-test-" + uuid4().hex[:8]
        cls.env = {
            **os.environ,
            "WEB_PORT": "0",
            "WEB_BIND_ADDRESS": "127.0.0.1",
            "SUBNET_PREFIX": os.environ.get("FINALIZE_SUBNET_PREFIX", "10.218"),
            "CONTAINER_RUNTIME": "runc",
            "LLM_UPSTREAM_INTERNAL": "true",
            "LLM_UPSTREAM_GATEWAY_MODE": "isolated",
            "DB_ROOT_PASSWORD": "",
            "DB_PASSWORD": "",
            "SECRETS_DIR": str(cls.secrets),
            "LLM_PROVIDER": "keyword",
            "ANTHROPIC_API_KEY": "",
            "OPENAI_COMPATIBLE_API_KEY": "",
            "LLM_API_BASE_URL": "http://llm-api:8000",
            "WEB_API_BASE_URL": "http://website-api:8080",
        }
        with (cls.directory / "products.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(("id", "name", "description", "image_url", "price"))
            writer.writerow(("P12", "טוסטר Quartz", "cookware", "https://example.invalid/12", 127))
            writer.writerow(("P99", "Unretrieved speaker", "audio", "https://example.invalid/99", 359))

        cls.addClassCleanup(cls.compose, "down", "--volumes")
        cls.compose("up", "-d", "--wait", "--wait-timeout", "120")
        cls.initial_products = cls.products("טוסטר Quartz")
        imported = subprocess.run(
            [str(ROOT / "scripts/csv_importer.sh"), str(cls.directory / "products.csv")],
            cwd=ROOT,
            env={**cls.env, "COMPOSE_PROJECT_NAME": cls.project, "COMPOSE_FILE": str(ROOT / "docker-compose.yml")},
            capture_output=True, text=True, timeout=60,
        )
        if imported.returncode or imported.stdout.strip() != "2":
            raise AssertionError(f"Expected two manually imported rows: {imported.stderr}")

    @classmethod
    def compose(cls, *args: str, override: Path | None = None) -> str:
        files = ["-f", str(ROOT / "docker-compose.yml")]
        if override is not None:
            files += ["-f", str(override)]
        result = subprocess.run(
            ["docker", "compose", "--project-name", cls.project, *files, *args],
            cwd=ROOT, env=cls.env, text=True, capture_output=True, timeout=150,
        )
        if result.returncode:
            raise AssertionError(f"Compose {args[0]} failed: {result.stderr[-3000:]}")
        return result.stdout

    @classmethod
    def products(cls, query: str) -> list[dict[str, str | int]]:
        address = cls.compose("port", "web", "8080").strip()
        with urlopen(f"http://{address}/search/{quote(query)}", timeout=10) as response:
            html = response.read().decode()
        match = re.search(r'<script id="initial-data" type="application/json">(.*?)</script>', html)
        if match is None:
            raise AssertionError("The shop did not return the initial product payload")
        return json.loads(match[1])["products"]

    def assert_product(self, products: list[dict[str, str | int]]) -> None:
        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "טוסטר Quartz")
        self.assertEqual(products[0]["price"], 127)

    def test_manual_import_populates_empty_catalog_and_survives_restart(self) -> None:
        self.assertEqual(self.initial_products, [])
        self.assert_product(self.products("טוסטר Quartz"))
        self.assertEqual(self.products("zzznomatch"), [])
        self.compose("restart", "db")
        self.compose("up", "-d", "--wait", "--wait-timeout", "120")
        self.assert_product(self.products("טוסטר Quartz"))

    def test_agent_refines_and_filters_unretrieved_id(self) -> None:
        override = self.directory / "agent.yml"
        override.write_text(
            "services:\n"
            "  llm-api:\n"
            "    volumes:\n"
            f"      - {ROOT / 'tests/finalize/provider.py'}:/srv/app/provider.py:ro\n"
            "    entrypoint: [/opt/venv/bin/uvicorn, provider:create, --factory, "
            "--host, 0.0.0.0, --port, '8000']\n",
            encoding="utf-8",
        )
        try:
            self.compose("up", "-d", "--wait", "--wait-timeout", "120", override=override)
            for query in ("a gift for a cook", "טוסטר", "Quartz", "טוסטר Quartz"):
                with self.subTest(query=query):
                    self.assert_product(self.products(query))
        except Exception as error:
            error.add_note(self.compose("logs", "--no-color", "--tail", "20", "llm-api", "web", override=override))
            raise
        finally:
            self.compose("up", "-d", "--wait", "--wait-timeout", "120")
