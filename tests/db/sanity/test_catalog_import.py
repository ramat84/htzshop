import csv
import json
import os
from pathlib import Path
import re
import subprocess
import time
import unittest


ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "migration/catalog_no_prices.csv"
IMPORTER = ROOT / "scripts/csv_importer.sh"
CLIENT = ROOT / "scripts/csv_importer_client.sh"


class CatalogImportSanity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        project = os.environ.get("DB_IMPORT_TEST_PROJECT")
        if not project:
            raise unittest.SkipTest("Set DB_IMPORT_TEST_PROJECT to a disposable Compose project")
        if not re.fullmatch(r"htzshop-db-verify[a-z0-9_-]*", project):
            raise ValueError("DB_IMPORT_TEST_PROJECT must start with htzshop-db-verify")
        if os.environ.get("COMPOSE_PROJECT_NAME") != project:
            raise ValueError("COMPOSE_PROJECT_NAME must match DB_IMPORT_TEST_PROJECT")
        if not all(os.environ.get(name) for name in ("SECRETS_DIR", "SUBNET_PREFIX")):
            raise ValueError("Set SECRETS_DIR and SUBNET_PREFIX for the disposable project")
        cls.project = project

    def run_command(self, args, *, sql=None):
        result = subprocess.run(
            args, cwd=ROOT, input=sql, text=True, encoding="utf-8",
            capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, f"{args[0]} failed: {result.stderr}")
        return result.stdout

    def sql(self, statement):
        return self.run_command(
            ["docker", "compose", "exec", "-T", "db", "sh", "-c", CLIENT.read_text()],
            sql=statement + "\n",
        ).splitlines()

    def test_db_service_has_no_host_port(self):
        output = self.run_command(["docker", "compose", "config", "--format", "json"])
        compose = json.loads(output)
        self.assertEqual(compose["name"], self.project)
        db_service = compose["services"]["db"]
        self.assertFalse(db_service.get("ports"), "DB publishes host ports")
        self.assertNotEqual(db_service.get("network_mode"), "host", "DB uses host networking")

    def test_fresh_schema_is_empty_and_manual_import_stores_all_fields(self):
        output = self.run_command(["docker", "compose", "config", "--format", "json"])
        self.assertEqual(json.loads(output)["name"], self.project)
        self.assertEqual(self.sql("""
            SELECT COUNT(*) FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products';
        """), ["1"], "The schema must exist when the database is healthy")
        catalog_count = self.sql("SELECT COUNT(*) FROM htzshop.products;")
        self.assertEqual(catalog_count, ["0"], "A fresh catalog must wait for manual import")
        started = time.perf_counter()
        output = self.run_command([str(IMPORTER), str(CATALOG)])
        elapsed = time.perf_counter() - started
        self.assertEqual(output.strip(), "1000", "Import should report 1,000 validated records")

        self.assertEqual(self.sql("""
            SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
            FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = 'htzshop';
        """), ["utf8mb4\tutf8mb4_unicode_ci"])
        self.assertEqual(self.sql("""
            SELECT ENGINE, TABLE_COLLATION FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products';
        """), ["InnoDB\tutf8mb4_unicode_ci"])
        self.assertEqual(self.sql("""
            SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE,
                   COALESCE(IF(DATA_TYPE = 'text', CHARACTER_OCTET_LENGTH,
                               CHARACTER_MAXIMUM_LENGTH), 0),
                   COALESCE(CHARACTER_SET_NAME, '-'),
                   IF(COLUMN_TYPE LIKE '%unsigned%', 'unsigned', '-'),
                   COALESCE(NULLIF(EXTRA, ''), '-')
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
            ORDER BY COLUMN_NAME;
        """), [
            "attributes\ttext\tNO\t65535\tutf8mb4\t-\t-",
            "brand\tvarchar\tNO\t255\tutf8mb4\t-\t-",
            "category\tvarchar\tNO\t255\tutf8mb4\t-\t-",
            "description\ttext\tNO\t65535\tutf8mb4\t-\t-",
            "english_description\tvarchar\tYES\t1024\tutf8mb4\t-\t-",
            "id\tint\tNO\t0\t-\t-\tauto_increment",
            "image\tvarchar\tNO\t255\tutf8mb4\t-\t-",
            "keywords\tvarchar\tYES\t512\tutf8mb4\t-\t-",
            "name\tvarchar\tNO\t255\tutf8mb4\t-\t-",
            "price\tmediumint\tNO\t0\t-\t-\t-",
            "subcategory\tvarchar\tNO\t255\tutf8mb4\t-\t-",
        ])
        self.assertEqual(self.sql("""
            SELECT INDEX_NAME, INDEX_TYPE, COLUMN_NAME, NON_UNIQUE, SEQ_IN_INDEX
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
            ORDER BY INDEX_NAME, SEQ_IN_INDEX;
        """), [
            "PRIMARY\tBTREE\tid\t0\t1",
            "products_description_fulltext\tFULLTEXT\tdescription\t1\t1",
            "products_name_fulltext\tFULLTEXT\tname\t1\t1",
        ])

        output = self.sql("""
            SELECT id, price, HEX(name), HEX(image), HEX(description), HEX(brand),
                   HEX(category), HEX(subcategory), HEX(attributes)
            FROM htzshop.products ORDER BY id;
        """)
        actual_rows = [line.split("\t") for line in output]
        with CATALOG.open(encoding="utf-8-sig", errors="ignore", newline="") as source:
            expected_rows = sorted(
                (int(re.sub(r"[^0-9]", "", row["id"])), int(row["price"]),
                 row["name"], row["image_url"], row["description"], row["brand"],
                 row["category"], row["subcategory"], row["attributes"])
                for row in csv.DictReader(source)
            )
        self.assertEqual(len(actual_rows), len(expected_rows))
        for actual, (product_id, price, *fields) in zip(actual_rows, expected_rows, strict=True):
            expected = [str(product_id), str(price)]
            expected.extend(field.encode("utf-8").hex().upper() for field in fields)
            self.assertEqual(actual, expected, f"Imported data differed for product {product_id}")
        print(f"Supplied catalog import baseline ({len(expected_rows)} rows): {elapsed:.3f}s")
