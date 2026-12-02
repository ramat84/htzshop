import json
import os
import re
import selectors
import subprocess
import sys
import time
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal


PAGE_SIZE = 1_000
MIN_ID = -(2**31)
MAX_ID = 2**31 - 1
MAX_ROW_TEXT_BYTES = 2 * 65_535 + 4 * (4 * 255 + 512 + 1024)
MAX_READ_BYTES = PAGE_SIZE * (MAX_ROW_TEXT_BYTES * 6 * 2 + 256) + 1024
MARKER = b"HTZSHOP_OPTIMIZE_END"
FINISH = f"SELECT '{MARKER.decode('ascii')}';\n"
ERROR_CODE = re.compile(rb"(?m)^ERROR ([0-9]{1,5}) \([A-Z0-9]+\)")
REPOSITORY = Path(__file__).resolve().parent.parent

PREFLIGHT = """
SET SESSION autocommit = 1;
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
SET SESSION innodb_table_lock_on_full_scan = OFF;
SET SESSION innodb_lock_wait_timeout = 0;
SET SESSION lock_wait_timeout = 0;
SET SESSION max_statement_time = 5;
SET SESSION sql_mode = 'STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION';
SELECT IF(
    EXISTS (
        SELECT 1 FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
          AND TABLE_TYPE = 'BASE TABLE' AND ENGINE = 'InnoDB'
    )
    AND EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products' AND INDEX_NAME = 'PRIMARY'
        GROUP BY INDEX_NAME HAVING COUNT(*) = 1 AND MIN(COLUMN_NAME) = 'id'
    )
    AND NOT EXISTS (
        SELECT 1 FROM information_schema.TRIGGERS
        WHERE EVENT_OBJECT_SCHEMA = 'htzshop' AND EVENT_OBJECT_TABLE = 'products'
    )
    AND 9 = (
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
          AND IS_GENERATED = 'NEVER'
          AND (
              (COLUMN_NAME = 'id' AND DATA_TYPE = 'int'
               AND COLUMN_TYPE NOT LIKE '%unsigned%' AND IS_NULLABLE = 'NO')
              OR (CHARACTER_SET_NAME = 'utf8mb4' AND (
                  (COLUMN_NAME IN ('name', 'brand', 'category', 'subcategory')
                   AND DATA_TYPE = 'varchar' AND CHARACTER_MAXIMUM_LENGTH = 255
                   AND IS_NULLABLE = 'NO')
                  OR (COLUMN_NAME IN ('description', 'attributes')
                      AND DATA_TYPE = 'text' AND IS_NULLABLE = 'NO')
                  OR (COLUMN_NAME IN ('keywords', 'english_description')
                      AND DATA_TYPE = 'varchar' AND IS_NULLABLE = 'YES'
                      AND COLUMN_DEFAULT = 'NULL' AND COLLATION_NAME = 'utf8mb4_unicode_ci'
                      AND CHARACTER_MAXIMUM_LENGTH = IF(COLUMN_NAME = 'keywords', 512, 1024))
              ))
          )
    ),
    CONCAT('READY:', CONNECTION_ID()), 'INCOMPATIBLE_SCHEMA'
);
"""

READ_SQL = """
SELECT HEX(JSON_ARRAY(id, name, description, brand, category, subcategory,
                      attributes, keywords, english_description))
FROM htzshop.products FORCE INDEX (PRIMARY)
WHERE (keywords IS NULL OR english_description IS NULL)
{lower_bound}
ORDER BY id
LIMIT ?
"""
WRITE_SQL = """
UPDATE htzshop.products FORCE INDEX (PRIMARY)
SET keywords = COALESCE(keywords, ?),
    english_description = COALESCE(english_description, ?)
WHERE id = ?
  AND (keywords IS NULL OR english_description IS NULL)
  AND CAST(name AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(description AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(brand AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(category AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(subcategory AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(attributes AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(keywords AS BINARY) <=> CAST(? AS BINARY)
  AND CAST(english_description AS BINARY) <=> CAST(? AS BINARY)
"""
PREPARE = (
    f"PREPARE optimize_first FROM '{READ_SQL.format(lower_bound='')}';\n"
    f"PREPARE optimize_next FROM '{READ_SQL.format(lower_bound='AND id > ?')}';\n"
    f"PREPARE optimize_write FROM '{WRITE_SQL}';\n"
)
WRITE = (
    "EXECUTE optimize_write USING "
    + ", ".join(f"@p{index}" for index in range(11))
    + ";\nSELECT ROW_COUNT();\n"
)


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    id: int
    name: str
    description: str
    brand: str
    category: str
    subcategory: str
    attributes: str
    keywords: str | None
    english_description: str | None


@dataclass(frozen=True, slots=True)
class Enrichment:
    keywords: str
    english_description: str


@dataclass(frozen=True, slots=True)
class WriteResult:
    status: Literal["updated", "stale", "busy", "unconfirmed"]
    elapsed_ms: float
    confirmed: bool


class OptimizationDatabaseError(Exception):
    pass


class _ClientError(OptimizationDatabaseError):
    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(f"{message} (MariaDB error {code})" if code else message)
        self.code = code


def _parameter(value: str | int | None) -> str:
    if value is None:
        return "NULL"
    if type(value) is int and MIN_ID <= value <= MAX_ID:
        return str(value)
    if isinstance(value, str):
        return f"CONVERT(X'{value.encode('utf-8').hex()}' USING utf8mb4)"
    raise OptimizationDatabaseError("Invalid database parameter.")


class OptimizeDatabase:
    def __init__(self) -> None:
        self._client: subprocess.Popen[bytes] | None = None
        self.connection_id: int | None = None

    def _connect(self) -> None:
        if self._client is not None:
            return
        deadline = time.monotonic() + 10
        try:
            self._client = subprocess.Popen(
                ["docker", "compose", "exec", "-T", "db",
                 "/srv/app/scripts/csv_importer_client.sh"],
                cwd=REPOSITORY, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, start_new_session=True,
            )
            for stream in (self._client.stdin, self._client.stdout, self._client.stderr):
                assert stream is not None
                os.set_blocking(stream.fileno(), False)
            ready = self._exchange(PREFLIGHT, deadline=deadline)
            if len(ready) != 1 or not re.fullmatch(rb"READY:[1-9][0-9]{0,19}", ready[0]):
                raise OptimizationDatabaseError("Database preflight rejected the products schema.")
            if self._exchange(PREPARE, deadline=deadline):
                raise OptimizationDatabaseError("Unexpected database preparation acknowledgement.")
            self.connection_id = int(ready[0].split(b":")[1])
        except OSError as error:
            self.close()
            raise OptimizationDatabaseError("Could not launch the database client.") from error
        except (OptimizationDatabaseError, KeyboardInterrupt):
            self.close()
            raise

    def _exchange(
        self, sql: str, *, deadline: float, max_output: int = 1024, max_records: int = 1
    ) -> list[bytes]:
        client = self._client
        assert client and client.stdin and client.stdout and client.stderr
        payload = memoryview((sql + FINISH).encode("ascii"))
        output = bytearray()
        stderr = bytearray()
        records: list[bytes] = []
        received = 0
        with selectors.DefaultSelector() as selector:
            selector.register(client.stdin, selectors.EVENT_WRITE)
            selector.register(client.stdout, selectors.EVENT_READ)
            selector.register(client.stderr, selectors.EVENT_READ)
            while time.monotonic() < deadline and selector.get_map():
                for key, _ in selector.select(max(0, deadline - time.monotonic())):
                    if time.monotonic() >= deadline:
                        break
                    try:
                        if key.fileobj is client.stdin:
                            payload = payload[os.write(key.fd, payload[:65_536]):]
                            if not payload:
                                selector.unregister(key.fileobj)
                            continue
                        chunk = os.read(key.fd, 65_536)
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        selector.unregister(key.fileobj)
                        continue
                    except OSError as error:
                        raise _ClientError("Database client I/O failed.") from error
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif key.fileobj is client.stderr:
                        stderr.extend(chunk)
                        del stderr[:-65_536]
                        match = ERROR_CODE.search(stderr)
                        if match:
                            raise _ClientError("Database statement failed.", int(match[1]))
                    else:
                        received += len(chunk)
                        if received > max_output:
                            raise OptimizationDatabaseError("Database output exceeded its frame limit.")
                        output.extend(chunk)
                        lines = output.split(b"\n")
                        output = lines.pop()
                        for index, line in enumerate(lines):
                            if line == MARKER:
                                if payload or index != len(lines) - 1 or output:
                                    raise OptimizationDatabaseError("Unexpected database frame data.")
                                return records
                            if len(records) >= max_records:
                                raise OptimizationDatabaseError("Too many database frame records.")
                            records.append(bytes(line))
                if not any(stream in selector.get_map() for stream in (
                    client.stdout.fileno(), client.stderr.fileno()
                )):
                    break
        raise _ClientError("Database acknowledgement was unavailable.")

    def list_eligible(self, after_id: int | None, limit: int) -> list[CatalogSnapshot]:
        if type(limit) is not int or not 1 <= limit <= PAGE_SIZE:
            raise OptimizationDatabaseError("Invalid database page size.")
        if after_id is not None and (type(after_id) is not int or not MIN_ID <= after_id <= MAX_ID):
            raise OptimizationDatabaseError("Invalid database page cursor.")
        self._connect()
        statement = (
            f"EXECUTE optimize_first USING {limit};\n" if after_id is None
            else f"EXECUTE optimize_next USING {_parameter(after_id)}, {limit};\n"
        )
        try:
            records = self._exchange(
                "SET SESSION max_statement_time = 5;\n" + statement,
                deadline=time.monotonic() + 10, max_output=MAX_READ_BYTES, max_records=limit,
            )
            rows: list[CatalogSnapshot] = []
            previous = MIN_ID - 1 if after_id is None else after_id
            for record in records:
                if not re.fullmatch(rb"[0-9A-F]+", record):
                    raise ValueError
                values = json.loads(bytes.fromhex(record.decode("ascii")).decode("utf-8"))
                if (
                    not isinstance(values, list) or len(values) != 9
                    or type(values[0]) is not int or not previous < values[0] <= MAX_ID
                    or not all(isinstance(value, str) for value in values[1:7])
                    or not all(value is None or isinstance(value, str) for value in values[7:])
                    or None not in values[7:]
                ):
                    raise ValueError
                rows.append(CatalogSnapshot(*values))
                previous = values[0]
            return rows
        except (ValueError, RecursionError) as error:
            self.close()
            raise OptimizationDatabaseError("Malformed database row frame.") from error
        except OptimizationDatabaseError:
            self.close()
            raise

    def write(self, snapshot: CatalogSnapshot, enrichment: Enrichment) -> WriteResult:
        self._connect()
        parameters = (
            enrichment.keywords, enrichment.english_description,
            *(getattr(snapshot, field.name) for field in fields(snapshot)),
        )
        bindings = ", ".join(
            f"@p{index} = {_parameter(value)}" for index, value in enumerate(parameters)
        )
        try:
            reply = self._exchange(
                f"SET SESSION max_statement_time = 0.05;\nSET {bindings};\n",
                deadline=time.monotonic() + 2,
            )
            if reply:
                raise OptimizationDatabaseError("Unexpected database parameter acknowledgement.")
        except OptimizationDatabaseError:
            self.close()
            raise
        start = time.monotonic()
        try:
            reply = self._exchange(WRITE, deadline=start + 2)
            elapsed = (time.monotonic() - start) * 1000
        except KeyboardInterrupt:
            elapsed = (time.monotonic() - start) * 1000
            self.close()
            print(
                f"row_id={snapshot.id} write_status=interrupted "
                f"confirmed=false elapsed_ms={elapsed:.3f}",
                file=sys.stderr,
            )
            raise
        except _ClientError as error:
            elapsed = (time.monotonic() - start) * 1000
            self.close()
            if error.code in (1205, 1213):
                return WriteResult("busy", elapsed, False)
            if error.code in (None, 1969, 2006, 2013, 2055):
                return WriteResult("unconfirmed", elapsed, False)
            raise OptimizationDatabaseError(
                f"{error} Row {snapshot.id} write release unconfirmed after {elapsed:.3f} ms."
            ) from error
        except OptimizationDatabaseError as error:
            elapsed = (time.monotonic() - start) * 1000
            self.close()
            raise OptimizationDatabaseError(
                f"{error} Row {snapshot.id} write release unconfirmed after {elapsed:.3f} ms."
            ) from error
        if reply == [b"1"]:
            return WriteResult("updated", elapsed, True)
        if reply == [b"0"]:
            return WriteResult("stale", elapsed, True)
        self.close()
        raise OptimizationDatabaseError(
            f"Invalid database write frame for row {snapshot.id} after {elapsed:.3f} ms."
        )

    def close(self) -> None:
        client, self._client = self._client, None
        self.connection_id = None
        if client is None:
            return
        if client.stdin:
            client.stdin.close()
        for action in (None, client.terminate, client.kill):
            try:
                if action is not None:
                    action()
                client.wait(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                continue
        for stream in (client.stdout, client.stderr):
            if stream:
                stream.close()
