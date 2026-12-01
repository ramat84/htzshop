import csv
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = os.getenv("DB_IMPORT_TEST_PROJECT")
LIVE = bool(
    PROJECT
    and PROJECT.startswith("htzshop-db-verify")
    and PROJECT == os.getenv("COMPOSE_PROJECT_NAME")
    and os.getenv("SECRETS_DIR")
    and os.getenv("SUBNET_PREFIX")
)
TEST_ID = 91_001


@unittest.skipUnless(LIVE, "requires an explicitly selected disposable Compose project")
class ImportTransactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.directory = Path(self.temp_dir.name)
        bootstrap = self.csv_file("bootstrap.csv", [])
        self.run_import(bootstrap)
        self.addCleanup(self.clear_rows)
        self.clear_rows()

    def sql(self, statement: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
        launcher = (ROOT / "scripts/csv_importer_client.sh").read_text()
        return subprocess.run(
            ["docker", "compose", "exec", "-T", "db", "sh", "-c", launcher],
            cwd=ROOT,
            input=statement,
            text=True,
            capture_output=True,
            check=check,
            timeout=30,
        )

    def clear_rows(self) -> None:
        self.sql(f"DELETE FROM htzshop.products WHERE id BETWEEN {TEST_ID} AND {TEST_ID + 9};")

    def csv_file(self, name: str, rows: list[tuple[str, str, str, str, str]]) -> Path:
        path = self.directory / name
        with path.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.writer(destination)
            writer.writerow(("productID", "name", "description", "image_url", "price"))
            writer.writerows(rows)
        return path

    def run_import(
        self, path: Path, *flags: str, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(ROOT / "scripts/csv_importer.sh"), "--id", "productID", *flags, str(path)],
            cwd=self.directory,
            text=True,
            capture_output=True,
            check=check,
            timeout=30,
        )

    def test_mapped_headers_and_text_round_trip(self) -> None:
        name = "עִבְרִית 🛒 'quoted' \\"
        description = "line one\nline two; \\q"
        path = self.csv_file("mapped.csv", [(f"P{TEST_ID}", name, description, "", "17")])
        path.write_bytes(path.read_bytes().replace(b"line one", b"line \xffone"))
        self.run_import(path)
        result = self.sql(
            f"SELECT HEX(name), HEX(description), HEX(image), price "
            f"FROM htzshop.products WHERE id = {TEST_ID};"
        )
        expected = f"{name.encode().hex().upper()}\t{description.encode().hex().upper()}\t\t17\n"
        self.assertEqual(result.stdout, expected)

    def test_default_preserves_existing_row_and_inserts_new_id(self) -> None:
        seed = self.csv_file("seed.csv", [(str(TEST_ID), "original", "", "", "11")])
        self.run_import(seed)
        changed = self.csv_file("changed.csv", [
            (str(TEST_ID), "changed", "", "", "22"),
            (str(TEST_ID + 1), "new", "", "", "33"),
        ])
        self.run_import(changed)
        result = self.sql(
            f"SELECT id, name, price FROM htzshop.products "
            f"WHERE id IN ({TEST_ID}, {TEST_ID + 1}) ORDER BY id;"
        )
        self.assertEqual(result.stdout, f"{TEST_ID}\toriginal\t11\n{TEST_ID + 1}\tnew\t33\n")

    def test_update_uses_last_record_for_repeated_id(self) -> None:
        seed = self.csv_file("seed.csv", [(str(TEST_ID), "original", "", "", "11")])
        self.run_import(seed)
        changed = self.csv_file("changed.csv", [
            (str(TEST_ID), "first", "", "", "22"),
            (str(TEST_ID), "last", "description", "image", "33"),
            (str(TEST_ID + 1), "new", "", "", "44"),
        ])
        self.run_import(changed, "--update")
        result = self.sql(
            f"SELECT name, description, image, price FROM htzshop.products "
            f"WHERE id IN ({TEST_ID}, {TEST_ID + 1}) ORDER BY id;"
        )
        self.assertEqual(result.stdout, "last\tdescription\timage\t33\nnew\t\t\t44\n")

    def test_concurrent_default_imports_store_one_row(self) -> None:
        left = self.csv_file("left.csv", [(str(TEST_ID), "left", "", "", "11")])
        right = self.csv_file("right.csv", [(str(TEST_ID), "right", "", "", "22")])
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(self.run_import, (left, right)))
        self.assertEqual([result.stdout for result in results], ["1\n", "1\n"])
        result = self.sql(f"SELECT name, price FROM htzshop.products WHERE id = {TEST_ID};")
        self.assertIn(result.stdout, ("left\t11\n", "right\t22\n"))

    def test_invalid_later_record_does_not_write_earlier_record(self) -> None:
        path = self.csv_file("invalid.csv", [
            (str(TEST_ID), "valid", "", "", "11"),
            (str(TEST_ID + 1), "invalid", "", "", ""),
        ])
        result = self.run_import(path, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("price", result.stderr)
        stored = self.sql(f"SELECT COUNT(*) FROM htzshop.products WHERE id = {TEST_ID};")
        self.assertEqual(stored.stdout, "0\n")

    def test_database_statement_failure_rolls_back_earlier_write(self) -> None:
        result = self.sql(
            f"START TRANSACTION;\n"
            f"INSERT INTO htzshop.products (id, name, price, image, description) VALUES ({TEST_ID}, 'new', 11, '', '');\n"
            f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'synthetic failure';\n"
            f"COMMIT;\n",
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("synthetic failure", result.stderr)
        stored = self.sql(f"SELECT COUNT(*) FROM htzshop.products WHERE id = {TEST_ID};")
        self.assertEqual(stored.stdout, "0\n")

    def test_incompatible_schema_fails_before_product_writes(self) -> None:
        self.sql("ALTER TABLE htzshop.products ADD COLUMN test_required INT NOT NULL;")
        self.addCleanup(
            self.sql, "ALTER TABLE htzshop.products DROP COLUMN test_required;"
        )
        path = self.csv_file("valid.csv", [(str(TEST_ID), "new", "", "", "11")])
        result = self.run_import(path, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("schema validation failed", result.stderr)
        stored = self.sql(f"SELECT COUNT(*) FROM htzshop.products WHERE id = {TEST_ID};")
        self.assertEqual(stored.stdout, "0\n")
