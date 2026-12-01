from __future__ import annotations

import unittest

from syntax import helpers


class ComposeSettingTests(unittest.TestCase):
    def test_database_mounts_legacy_root_secret_read_only(self) -> None:
        config = helpers.rendered(dev=False, env_file_lines=(
            "SECRETS_DIR='/example/secret folder'",
        ))
        db = config["services"]["db"]
        mounts = [mount for mount in db["volumes"] if mount["type"] == "bind"]
        self.assertEqual([("/run/htzshop-secrets", "/example/secret folder")], [
            (mount["target"], mount["source"]) for mount in mounts
        ])
        self.assertTrue(mounts[0]["read_only"])

    def test_legacy_catalog_settings_do_not_attach_a_startup_catalog(self) -> None:
        config = helpers.rendered(dev=False, env_file_lines=(
            "CATALOG_DIR='/example/catalog folder'",
            "CATALOG_FILENAME=products.csv",
        ))
        db = config["services"]["db"]
        self.assertNotIn("CATALOG_FILENAME", db["environment"])
        self.assertNotIn("/catalog", {mount["target"] for mount in db["volumes"]})

    def test_missing_provider_has_no_implicit_live_configuration(self) -> None:
        config = helpers.rendered(dev=False)
        llm = config["services"]["llm-api"]["environment"]
        for name in ("LLM_PROVIDER", "LLM_FORCE_HTTP", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL",
                     "OPENAI_COMPATIBLE_BASE_URL", "OPENAI_COMPATIBLE_MODEL"):
            with self.subTest(setting=name):
                self.assertEqual("", llm[name])
