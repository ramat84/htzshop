import csv
import json
import os
import re
import select
import signal
import subprocess
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, BrokenBarrierError, Event, Thread
import unittest

from support import COMPOSE, ROOT, SQL_CLIENT, sql


KEYWORDS = "מטחנה קפה coffee grinder"
DESCRIPTION = "A stainless steel coffee grinder with 12 settings."
CATALOG_TEXT = "מטחנת קפה מנירוסטה עם 12 דרגות"
FIRST_ID = -2147483648
LAST_ID = FIRST_ID + 2005


def literal(value):
    return "CONVERT(X'%s' USING utf8mb4)" % value.encode("utf-8").hex()


def valid_response():
    return 200, json.dumps({"keywords": KEYWORDS, "english_description": DESCRIPTION})


@contextmanager
def provider(respond):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            catalog = json.loads(body["messages"][1]["content"])
            requests.append((self.path, body, catalog))
            status, content = respond(catalog)
            body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        env = os.environ.copy()
        env.update(OPENAI_COMPATIBLE_BASE_URL=f"http://127.0.0.1:{server.server_port}/fixture",
                   OPENAI_COMPATIBLE_MODEL="catalog-fixture")
        env.pop("OPENAI_COMPATIBLE_API_KEY", None)
        try:
            yield env, requests
        finally:
            server.shutdown()
            worker.join()


class BackfillRegression(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sql, f"DELETE FROM htzshop.products WHERE id BETWEEN {FIRST_ID} AND {LAST_ID};")
        sql(f"DELETE FROM htzshop.products WHERE id BETWEEN {FIRST_ID} AND {LAST_ID};")

    def seed(self, count=1):
        rows = ",\n".join(
            f"({row_id}, 'Fixture {row_id}', 25, 'https://fixture.invalid/image', "
            f"{literal(CATALOG_TEXT)}, 'Grind', 'Kitchen', 'Coffee', '12 settings')"
            for row_id in range(FIRST_ID, FIRST_ID + count)
        )
        sql(f"""
            INSERT INTO htzshop.products
            (id, name, price, image, description, brand, category, subcategory, attributes)
            VALUES {rows};
        """)

    def run_cli(self, env, *args, timeout=600):
        return subprocess.run([str(ROOT / "scripts/optimize.sh"), *args], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=timeout)

    def assert_outcome(self, result, code, unresolved):
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn(f"unresolved={str(unresolved).lower()}", result.stdout)

    def restart_database(self):
        for args in (
            ["restart", "db"],
            ["up", "-d", "--no-build", "--no-recreate", "--pull", "never",
             "--wait", "--wait-timeout", "60", "db"],
        ):
            result = subprocess.run([*COMPOSE, *args], cwd=ROOT, capture_output=True,
                                    text=True, timeout=70)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def legacy_fields(self):
        return sql(f"""
            SELECT id, price, HEX(name), HEX(image), HEX(description), HEX(brand),
                   HEX(category), HEX(subcategory), HEX(attributes)
            FROM htzshop.products WHERE id BETWEEN {FIRST_ID} AND {LAST_ID} ORDER BY id;
        """).strip()

    def enrichment(self):
        return sql(f"""
            SELECT id, keywords, english_description FROM htzshop.products
            WHERE id BETWEEN {FIRST_ID} AND {LAST_ID} ORDER BY id;
        """).splitlines()

    def test_fresh_schema_has_nullable_enrichment_with_expected_collations(self):
        self.seed()
        columns = sql("""
            SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COLLATION_NAME
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
              AND COLUMN_NAME IN ('keywords', 'english_description')
            ORDER BY COLUMN_NAME;
        """).splitlines()
        self.assertEqual(columns, [
            "english_description\tvarchar(1024)\tYES\tNULL\tutf8mb4_unicode_ci",
            "keywords\tvarchar(512)\tYES\tNULL\tutf8mb4_unicode_ci",
        ])
        self.assertEqual(self.enrichment(), [f"{FIRST_ID}\tNULL\tNULL"])

    def test_legacy_schema_upgrade_preserves_all_catalog_bytes_and_is_repeatable(self):
        sql("""
            CREATE TABLE htzshop.products_legacy_fixture LIKE htzshop.products;
            ALTER TABLE htzshop.products_legacy_fixture
                DROP COLUMN keywords, DROP COLUMN english_description,
                ALGORITHM=COPY, LOCK=SHARED;
            RENAME TABLE htzshop.products TO htzshop.products_upgrade_backup,
                htzshop.products_legacy_fixture TO htzshop.products;
        """)
        self.addCleanup(sql, """
            DROP TABLE htzshop.products;
            RENAME TABLE htzshop.products_upgrade_backup TO htzshop.products;
        """)
        self.seed()
        before = self.legacy_fields()
        self.restart_database()
        self.assertEqual(self.enrichment(), [f"{FIRST_ID}\tNULL\tNULL"])
        sql(f"""
            UPDATE htzshop.products SET keywords = {literal(KEYWORDS)},
                english_description = {literal(DESCRIPTION)} WHERE id = {FIRST_ID};
        """)
        self.restart_database()
        self.assertEqual(self.legacy_fields(), before)
        self.assertEqual(self.enrichment(), [f"{FIRST_ID}\t{KEYWORDS}\t{DESCRIPTION}"])

    def test_batches_2005_eligible_rows_preserve_fields_and_skip_completed_on_rerun(self):
        self.seed(2006)
        sql(f"""
            UPDATE htzshop.products SET keywords = 'prior keywords',
                english_description = 'Prior description.' WHERE id = {LAST_ID};
        """)
        before = self.legacy_fields()
        with provider(lambda _: valid_response()) as (env, requests):
            result = self.run_cli(env)
            self.assert_outcome(result, 0, False)
            self.assertEqual(re.findall(r"page_size=(\d+)", result.stdout), ["1000", "1000", "5", "0", "0"])
            self.assertEqual(len(requests), 2005)
            self.assertEqual([catalog["name"] for _, _, catalog in requests],
                             [f"Fixture {row_id}" for row_id in range(FIRST_ID, LAST_ID)])
            path, body, catalog = requests[0]
            self.assertEqual(path, "/fixture/chat/completions")
            self.assertEqual((body["model"], body["temperature"], body["max_tokens"]),
                             ("catalog-fixture", 0, 2048))
            self.assertEqual(catalog, {
                "name": f"Fixture {FIRST_ID}", "description": CATALOG_TEXT,
                "brand": "Grind", "category": "Kitchen", "subcategory": "Coffee",
                "attributes": "12 settings",
            })
            self.assert_outcome(self.run_cli(env), 0, False)
            self.assertEqual(len(requests), 2005, "Rerun generated text for a completed row")
        self.assertEqual(self.legacy_fields(), before)
        self.assertEqual(self.enrichment(), [
            *(f"{row_id}\t{KEYWORDS}\t{DESCRIPTION}" for row_id in range(FIRST_ID, LAST_ID)),
            f"{LAST_ID}\tprior keywords\tPrior description.",
        ])

    def test_parallel_backfill_generates_and_writes_each_row_once(self):
        self.seed(6)
        simultaneous_requests = Barrier(3, timeout=5)

        def respond(_):
            try:
                simultaneous_requests.wait()
            except BrokenBarrierError:
                return 503, "Expected three concurrent requests"
            return valid_response()

        with provider(respond) as (env, requests):
            result = self.run_cli(env, "--parallel", "3", timeout=30)
            self.assert_outcome(result, 0, False)
            self.assertIn("updated=6 failed=0 conflicted=0", result.stdout)
            self.assertCountEqual(
                [catalog["name"] for _, _, catalog in requests],
                [f"Fixture {row_id}" for row_id in range(FIRST_ID, FIRST_ID + 6)],
            )
        self.assertEqual(self.enrichment(), [
            f"{row_id}\t{KEYWORDS}\t{DESCRIPTION}"
            for row_id in range(FIRST_ID, FIRST_ID + 6)
        ])

    def test_malformed_and_oversize_output_and_provider_failure_leave_rows_recoverable(self):
        invalid = [
            (200, "{"),
            (200, '{"keywords":"עברית English","keywords":"עברית twice","english_description":"English"}'),
            (200, json.dumps({"keywords": "עברית English", "english_description": "x" * 1025})),
            (200, "x" * 65537),
            (503, "unavailable"),
        ]
        self.seed(len(invalid) + 1)
        sql(f"UPDATE htzshop.products SET keywords = 'trusted keywords' WHERE id = {FIRST_ID};")
        before = self.legacy_fields()

        def respond(catalog):
            index = int(catalog["name"].split()[-1]) - FIRST_ID
            return invalid[index] if index < len(invalid) else valid_response()

        with provider(respond) as (env, requests):
            result = self.run_cli(env, timeout=60)
            self.assert_outcome(result, 1, True)
            self.assertIn(f"updated=1 failed={len(invalid) * 3}", result.stdout)
            self.assertEqual(len(requests), len(invalid) * 3 + 1)
        self.assertEqual(self.enrichment(), [
            f"{FIRST_ID}\ttrusted keywords\tNULL",
            *(f"{FIRST_ID + offset}\tNULL\tNULL" for offset in range(1, len(invalid))),
            f"{FIRST_ID + len(invalid)}\t{KEYWORDS}\t{DESCRIPTION}",
        ])
        with provider(lambda _: valid_response()) as (env, requests):
            self.assert_outcome(self.run_cli(env, timeout=60), 0, False)
            self.assertEqual(len(requests), len(invalid))
        self.assertEqual(self.legacy_fields(), before)
        self.assertEqual(self.enrichment()[0], f"{FIRST_ID}\ttrusted keywords\t{DESCRIPTION}")

    def test_stale_generation_preserves_competing_update_and_rereads_edited_source(self):
        self.seed(2)
        edited_id = FIRST_ID + 1
        name_counts = {}

        def respond(catalog):
            name = catalog["name"]
            name_counts[name] = name_counts.get(name, 0) + 1
            if name == f"Fixture {FIRST_ID}":
                sql(f"""
                    UPDATE htzshop.products SET keywords = 'competing keywords',
                        english_description = 'Competing description.' WHERE id = {FIRST_ID};
                """)
            elif name_counts[name] == 1:
                sql(f"UPDATE htzshop.products SET attributes = '24 settings' WHERE id = {edited_id};")
            return 200, json.dumps({
                "keywords": KEYWORDS,
                "english_description": f"A coffee grinder with {catalog['attributes']}.",
            })

        with provider(respond) as (env, _):
            result = self.run_cli(env, timeout=60)
            self.assert_outcome(result, 0, False)
            self.assertIn("conflicted=2", result.stdout)
        self.assertEqual(name_counts, {f"Fixture {FIRST_ID}": 1, f"Fixture {edited_id}": 2})
        self.assertEqual(self.enrichment(), [
            f"{FIRST_ID}\tcompeting keywords\tCompeting description.",
            f"{edited_id}\t{KEYWORDS}\tA coffee grinder with 24 settings.",
        ])

    def test_provider_deadline_leaves_row_eligible_and_auth_failure_stops_run(self):
        self.seed(2)
        release = Event()
        attempts = 0

        def respond(catalog):
            nonlocal attempts
            if catalog["name"] == f"Fixture {FIRST_ID}":
                attempts += 1
                if attempts == 1:
                    release.wait(45)
                    return valid_response()
                return 401, "fixture credentials rejected"
            return valid_response()

        with provider(respond) as (env, requests):
            try:
                result = self.run_cli(env, timeout=45)
                self.assert_outcome(result, 1, True)
                self.assertRegex(result.stderr, r"Provider request (deadline expired|failed)\.")
                self.assertIn("updated=1 failed=2", result.stdout)
                self.assertEqual(len(requests), 3)
            finally:
                release.set()
        self.assertEqual(self.enrichment(), [
            f"{FIRST_ID}\tNULL\tNULL", f"{FIRST_ID + 1}\t{KEYWORDS}\t{DESCRIPTION}",
        ])
        with provider(lambda _: valid_response()) as (env, requests):
            self.assert_outcome(self.run_cli(env, timeout=60), 0, False)
            self.assertEqual(len(requests), 1)

    def test_locked_row_remains_eligible_while_later_id_updates_then_resumes(self):
        self.seed(2)
        with subprocess.Popen(SQL_CLIENT, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True) as lock:
            try:
                lock.stdin.write(f"""
                    START TRANSACTION;
                    SELECT id FROM htzshop.products WHERE id = {FIRST_ID} FOR UPDATE;
                """)
                lock.stdin.flush()
                readable, _, _ = select.select([lock.stdout], [], [], 10)
                self.assertTrue(readable, "Competing transaction did not acknowledge its row lock")
                self.assertEqual(lock.stdout.readline().strip(), str(FIRST_ID))
                with provider(lambda _: valid_response()) as (env, requests):
                    result = self.run_cli(env, timeout=20)
                    self.assert_outcome(result, 1, True)
                    self.assertIn("updated=1 failed=0 conflicted=3", result.stdout)
                    self.assertEqual(result.stderr.count("write_status=busy"), 3)
                    self.assertEqual(len(requests), 4)
            finally:
                if lock.poll() is None:
                    try:
                        lock.communicate("ROLLBACK;\n", timeout=10)
                    except subprocess.TimeoutExpired:
                        lock.kill()
                        lock.communicate(timeout=10)
                        raise
        self.assertEqual(self.enrichment(), [
            f"{FIRST_ID}\tNULL\tNULL", f"{FIRST_ID + 1}\t{KEYWORDS}\t{DESCRIPTION}",
        ])
        with provider(lambda _: valid_response()) as (env, requests):
            self.assert_outcome(self.run_cli(env, timeout=60), 0, False)
            self.assertEqual(len(requests), 1)

    def test_interrupt_during_second_generation_preserves_first_write_and_allows_resume(self):
        self.seed(2)
        generating = Event()
        release = Event()

        def respond(catalog):
            if catalog["name"] == f"Fixture {FIRST_ID + 1}":
                generating.set()
                release.wait(20)
            return valid_response()

        with provider(respond) as (env, _):
            with subprocess.Popen([str(ROOT / "scripts/optimize.sh")], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                try:
                    self.assertTrue(generating.wait(15), "Second provider request did not arrive")
                    process.send_signal(signal.SIGINT)
                    stdout, stderr = process.communicate(timeout=10)
                    self.assertEqual(process.returncode, 130, stdout + stderr)
                    self.assertIn("unresolved=true", stdout)
                finally:
                    release.set()
                    if process.poll() is None:
                        process.kill()
                        process.communicate(timeout=10)
        self.assertEqual(self.enrichment(), [
            f"{FIRST_ID}\t{KEYWORDS}\t{DESCRIPTION}", f"{FIRST_ID + 1}\tNULL\tNULL",
        ])
        with provider(lambda _: valid_response()) as (env, requests):
            self.assert_outcome(self.run_cli(env, timeout=60), 0, False)
            self.assertEqual(len(requests), 1)

    def test_csv_insert_and_update_preserve_enrichment(self):
        importer_id = 970001
        self.addCleanup(sql, f"DELETE FROM htzshop.products WHERE id = {importer_id};")
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "fixture.csv"

            def run_import(name, *flags):
                with catalog.open("w", encoding="utf-8", newline="") as output:
                    writer = csv.writer(output)
                    writer.writerow(["id", "name", "price", "image_url", "description"])
                    writer.writerow([importer_id, name, 25, "", CATALOG_TEXT])
                result = subprocess.run(
                    [str(ROOT / "scripts/csv_importer.sh"), *flags, str(catalog)], cwd=ROOT,
                    capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            run_import("Original")
            sql(f"""
                UPDATE htzshop.products SET keywords = {literal(KEYWORDS)},
                    english_description = {literal(DESCRIPTION)} WHERE id = {importer_id};
            """)
            query = f"SELECT name, keywords, english_description FROM htzshop.products WHERE id={importer_id};"
            run_import("Ignored")
            self.assertEqual(sql(query).strip(), f"Original\t{KEYWORDS}\t{DESCRIPTION}")
            run_import("Edited", "--update")
            self.assertEqual(sql(query).strip(), f"Edited\t{KEYWORDS}\t{DESCRIPTION}")
