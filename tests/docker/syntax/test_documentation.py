from __future__ import annotations

import unittest

import support
from syntax import helpers


class DockerDocumentationTests(unittest.TestCase):
    def test_local_and_sandbox_start_documentation_matches_compose(self) -> None:
        local = helpers.read("docs/code/docker-local.md")
        sandbox = helpers.read("docs/code/docker-sandbox.md")
        for fragment in ("docker compose config -q", "docker compose up --build --wait",
                         "http://127.0.0.1:8080/", ".env.example",
                         "./scripts/csv_importer.sh migration/catalog_no_prices.csv"):
            self.assertIn(fragment, local)
        for fragment in ("./scripts/start.sh --sandbox --dev", "./scripts/start-sandbox.sh",
                         "docker-compose.runsc.yml", "api.anthropic.com:443"):
            self.assertIn(fragment, sandbox)

    def test_dotenv_and_legacy_root_secret_are_ignored(self) -> None:
        for file in (".env", "secrets/db_root_password"):
            with self.subTest(file=file):
                self.assertEqual(0, support.run(["git", "check-ignore", "-q", "--", file]).returncode)

    def test_example_includes_provider_settings_without_credentials(self) -> None:
        dotenv = helpers.read(".env.example")
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "OPENAI_COMPATIBLE_API_KEY",
                    "DB_PASSWORD", "DB_ROOT_PASSWORD"):
            with self.subTest(key=key):
                self.assertRegex(dotenv, rf"(?m)^#?\s*{key}=\s*$")

    def test_relative_links_from_docker_docs_resolve(self) -> None:
        import re

        for path in helpers.DOCUMENTS:
            document = helpers.REPOSITORY / path
            for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", helpers.read(path)):
                filename = link.partition("#")[0]
                if filename and "://" not in filename:
                    with self.subTest(document=path, link=link):
                        self.assertTrue((document.parent / filename).is_file())

    def test_example_documents_each_compose_override(self) -> None:
        import re

        example = set(re.findall(r"(?m)^#?\s*([A-Z][A-Z0-9_]+)=", helpers.read(".env.example")))
        compose_file = helpers.read("docker-compose.yml") + helpers.read("docker-compose.runsc.yml")
        used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]+):-", compose_file))
        self.assertEqual(set(), used - example)
