import contextlib
import io
import json
import os
import re
import selectors
import subprocess
import threading
import time
import unittest

from optimize import run_backfill
from optimize_db import (
    WRITE_SQL,
    CatalogSnapshot,
    Enrichment,
    OptimizationDatabaseError,
    OptimizeDatabase,
)
from support import ROOT, SQL_CLIENT, sql


REPETITIONS = 20
TARGET = 210001
OTHER = 210002
TARGET_MS = 100
ENRICHMENT = Enrichment("מברג screwdriver", "A steel screwdriver.")


class Observer:
    def __enter__(self) -> 'Observer':
        self.process = subprocess.Popen(
            SQL_CLIENT, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.buffer = b""
        return self

    def __exit__(self, *exc: object) -> None:
        self.process.stdin.close()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=2)
        self.process.stdout.close()
        self.process.stderr.close()

    def execute(self, query: str) -> str:
        self.process.stdin.write((query + "\nSELECT 'OBSERVER_DONE';\n").encode())
        self.process.stdin.flush()
        deadline = time.monotonic() + 2
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while b"OBSERVER_DONE\n" not in self.buffer:
                if not selector.select(max(0, deadline - time.monotonic())):
                    raise AssertionError(f"No acknowledgement from observer for {query}")
                chunk = os.read(self.process.stdout.fileno(), 4096)
                if not chunk:
                    error = self.process.stderr.read().decode()
                    raise AssertionError(f"Observer failed for {query}: {error}")
                self.buffer += chunk
        response, self.buffer = self.buffer.split(b"OBSERVER_DONE\n", 1)
        return response.decode().strip()


class DelayedAcknowledgementDatabase(OptimizeDatabase):
    def _exchange(
        self, sql: str, *, deadline: float, max_output: int = 1024, max_records: int = 1
    ) -> list[bytes]:
        result = super()._exchange(
            sql, deadline=deadline, max_output=max_output, max_records=max_records,
        )
        if sql.startswith("EXECUTE optimize_write"):
            time.sleep(0.110)
        return result


class LockDurationTests(unittest.TestCase):
    def setUp(self) -> None:
        sql(f"""
            INSERT INTO htzshop.products (id, name, price, image, description)
            VALUES ({TARGET}, 'Steel screwdriver', 10, '', ''), ({OTHER}, 'Test marker', 10, '', '');
        """)
        self.addCleanup(sql, f"DELETE FROM htzshop.products WHERE id IN ({TARGET}, {OTHER});")
        self.measurements: list[dict[str, str | float | bool]] = []
        self.addCleanup(self.report_bounds)

    def report_bounds(self) -> None:
        print("LOCK_DURATION " + json.dumps(self.measurements), flush=True)

    def warmed_writer(self) -> tuple[OptimizeDatabase, CatalogSnapshot, CatalogSnapshot]:
        database = OptimizeDatabase()
        self.addCleanup(database.close)
        snapshots = database.list_eligible(TARGET - 1, 2)
        self.assertEqual([row.id for row in snapshots], [TARGET, OTHER])
        return database, *snapshots

    def reset(self, observer: Observer) -> None:
        observer.execute(f"""
            UPDATE htzshop.products SET keywords=NULL, english_description=NULL
            WHERE id IN ({TARGET}, {OTHER});
        """)

    def bound(self, case: str, elapsed_ms: float, source: str, status: str) -> None:
        self.measurements.append({
            "case": case, "ms": round(elapsed_ms, 3), "source": source,
            "status": status, "overrun": elapsed_ms > TARGET_MS,
        })

    def assert_bounds(self) -> None:
        overruns = [item for item in self.measurements if item.get("overrun")]
        self.assertEqual(overruns, [], "Confirmed conservative bounds above 100 ms")

    def test_warm_commits_acknowledge_within_100_ms(self) -> None:
        database, target, _ = self.warmed_writer()
        with Observer() as observer:
            observer.execute("SELECT 1;")
            warmup = database.write(target, ENRICHMENT)
            self.assertEqual(warmup.status, "updated")
            for _ in range(REPETITIONS):
                self.reset(observer)
                result = database.write(target, ENRICHMENT)
                self.assertEqual((result.status, result.confirmed), ("updated", True))
                self.bound("uncontended_commit", result.elapsed_ms, "writer_ack", result.status)
            self.assertEqual(observer.execute(f"""
                SELECT CONCAT(keywords, '|', english_description)
                FROM htzshop.products WHERE id = {TARGET};
            """), "מברג screwdriver|A steel screwdriver.")
        self.assert_bounds()

    def test_contending_writer_reports_busy_and_unrelated_access_completes(self) -> None:
        with Observer() as holder, Observer() as observer:
            holder.execute("SELECT 1;")
            observer.execute("SET SESSION innodb_lock_wait_timeout = 0;")
            for attempt in range(REPETITIONS + 1):
                database, target, other = self.warmed_writer()
                try:
                    self.assertEqual(holder.execute(f"""
                        START TRANSACTION;
                        SELECT id FROM htzshop.products WHERE id = {TARGET} FOR UPDATE;
                    """), str(TARGET))
                    result = database.write(other, ENRICHMENT)
                    self.assertEqual((result.status, result.confirmed), ("updated", True))
                    if attempt:
                        self.bound("unrelated_commit_under_contention", result.elapsed_ms,
                                   "writer_ack", result.status)
                    self.assertEqual(observer.execute(f"""
                        UPDATE htzshop.products SET price = price + 1 WHERE id = {OTHER};
                        SELECT price FROM htzshop.products WHERE id = {OTHER};
                    """), str(11 + attempt))
                    busy = database.write(target, ENRICHMENT)
                    self.assertEqual((busy.status, busy.confirmed), ("busy", False))
                    self.assertLess(busy.elapsed_ms, 50, "Busy acknowledgement exceeded the SQL budget")
                    if attempt:
                        self.measurements.append({
                            "case": "already_locked_target", "ms": round(busy.elapsed_ms, 3),
                            "source": "write_error_ack", "status": busy.status,
                        })
                finally:
                    holder.execute("ROLLBACK;")
                    database.close()
                self.reset(observer)
        self.assert_bounds()

    def test_rollback_releases_primary_record_and_preserves_original(self) -> None:
        with Observer() as observer:
            observer.execute("SET SESSION innodb_lock_wait_timeout = 0;")
            for attempt in range(REPETITIONS + 1):
                database, target, _ = self.warmed_writer()
                writer = database.connection_id
                sql(f"""
                    CREATE TRIGGER htzshop.qa_lock_rollback AFTER UPDATE ON htzshop.products
                    FOR EACH ROW
                    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'QA injected rollback';
                """)
                try:
                    start = time.monotonic()
                    with self.assertRaisesRegex(OptimizationDatabaseError, "MariaDB error 1644"):
                        database.write(target, ENRICHMENT)
                    ended, restored = observer.execute(f"""
                        SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE ID = {writer};
                        START TRANSACTION;
                        SELECT CONCAT(id, ':', keywords IS NULL, ':', english_description IS NULL)
                        FROM htzshop.products WHERE id = {TARGET} FOR UPDATE;
                        ROLLBACK;
                    """).splitlines()
                    elapsed_ms = (time.monotonic() - start) * 1000
                    self.assertEqual((ended, restored), ("0", f"{TARGET}:1:1"))
                    if attempt:
                        self.bound("rollback", elapsed_ms, "independent_observer_ack", "released")
                finally:
                    database.close()
                    sql("DROP TRIGGER IF EXISTS htzshop.qa_lock_rollback;")
        self.assert_bounds()

    def test_slow_generation_leaves_target_writable(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        first = True

        class GatedProvider:
            def generate(self, snapshot: CatalogSnapshot) -> Enrichment:
                nonlocal first
                if first:
                    first = False
                    entered.set()
                    if not release.wait(timeout=5):
                        raise AssertionError("Generation gate was not released")
                return ENRICHMENT

        result = []
        worker = threading.Thread(target=lambda: result.append(run_backfill(OptimizeDatabase(), GatedProvider())))
        with Observer() as observer:
            observer.execute("SET SESSION innodb_lock_wait_timeout = 0;")
            worker.start()
            try:
                self.assertTrue(entered.wait(5), "Provider was never called")
                self.assertEqual(observer.execute(f"""
                    UPDATE htzshop.products SET price = price + 1 WHERE id = {TARGET};
                    SELECT price, keywords FROM htzshop.products WHERE id = {TARGET};
                """), "11\tNULL")
            finally:
                release.set()
                worker.join(timeout=10)
        self.assertFalse(worker.is_alive(), "Backfill did not finish after provider release")
        self.assertEqual(result, [0])

    def test_delayed_acknowledgement_is_reported_as_overrun(self) -> None:
        output = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            class FixtureProvider:
                def generate(self, snapshot: CatalogSnapshot) -> Enrichment:
                    return ENRICHMENT

            status = run_backfill(DelayedAcknowledgementDatabase(), FixtureProvider())
        self.assertEqual(status, 0, errors.getvalue())
        self.assertIn("overruns=2", output.getvalue())
        overruns = re.findall(r"row_id=(\d+) upper_bound_overrun_ms=(\d+\.\d+)", errors.getvalue())
        self.assertEqual([int(row_id) for row_id, _ in overruns], [TARGET, OTHER])
        for _, elapsed_ms in overruns:
            self.assertGreater(float(elapsed_ms), TARGET_MS)
            self.bound("delayed_ack_diagnostic", float(elapsed_ms), "writer_ack", "updated")

    def test_write_plan_and_session_history_use_primary_key_without_broad_lock_commands(self) -> None:
        settings = sql("SELECT @@GLOBAL.general_log, @@GLOBAL.log_output;").split("\t")
        self.addCleanup(sql, f"SET GLOBAL general_log = {int(settings[0])}, log_output = '{settings[1]}';")
        sql("SET GLOBAL log_output = 'TABLE', general_log = ON;")
        database, target, _ = self.warmed_writer()
        writer = database.connection_id
        result = database.write(target, ENRICHMENT)
        self.assertEqual((result.status, result.confirmed), ("updated", True))
        database.close()
        logs = sql(f"""
            SELECT argument FROM mysql.general_log
            WHERE thread_id = {writer} AND command_type IN ('Query', 'Prepare', 'Execute')
            ORDER BY event_time;
        """)
        for setting in (
            "autocommit = 1", "ISOLATION LEVEL READ COMMITTED",
            "innodb_table_lock_on_full_scan = OFF", "innodb_lock_wait_timeout = 0",
            "lock_wait_timeout = 0", "max_statement_time = 0.05",
        ):
            self.assertIn(setting, logs)
        self.assertIn("EXECUTE optimize_write USING", logs)
        self.assertNotRegex(logs.upper(), r"\b(?:LOCK TABLES?|FLUSH TABLES|BACKUP STAGE)\b|\bGET_LOCK\s*\(")
        # EXPLAIN the production statement with concrete values for its bindings.
        columns = [
            "'enriched'", "'translated'", str(TARGET), "'Steel screwdriver'",
            "''", "''", "''", "''", "''", "NULL", "NULL",
        ]
        statement = WRITE_SQL
        for value in columns:
            statement = statement.replace("?", value, 1)
        plan = json.loads(sql(f"EXPLAIN FORMAT=JSON {statement};").replace(r"\n", "\n").replace(r"\t", "\t"))
        table = plan["query_block"]["table"]
        self.assertEqual(table["key"], "PRIMARY", plan)
        self.assertEqual(table["rows"], 1, plan)
