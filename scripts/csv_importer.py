import argparse
import csv
import re
import stat
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, fields
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
SCHEMA_MARKER = b"HTZSHOP_IMPORT_SCHEMA_READY"
GUARD_MARKER = b"HTZSHOP_IMPORT_SCHEMA_CHECKED"
COMMIT_MARKER = b"HTZSHOP_IMPORT_COMMITTED"
REQUIRED_COLUMNS = ("id", "name", "price", "image", "description")
METADATA_COLUMNS = ("brand", "category", "subcategory", "attributes")
CONNECTION_ERROR_CODES = {"2002", "2003", "2006", "2013", "2055"}


class CsvInputError(Exception):
    pass


class ProductImportError(Exception):
    pass


@dataclass(frozen=True)
class CsvHeaders:
    id: str = "id"
    name: str = "name"
    description: str = "description"
    image_url: str = "image_url"
    price: str = "price"


@dataclass(frozen=True)
class Product:
    id: int
    name: str
    price: int
    image: str
    description: str
    brand: str | None = None
    category: str | None = None
    subcategory: str | None = None
    attributes: str | None = None


def parse_id(value: str, field: str) -> int:
    digits: str = re.sub(r"[^0-9]", "", value).lstrip("0")
    if 0 < len(digits) <= 10:
        product_id: int = int(digits)
        if product_id <= 2_147_483_647:
            return product_id
    raise CsvInputError(f"field {field!r} must contain an ID from 1 to 2147483647")


def parse_price(value: str, field: str) -> int:
    value = value.strip()
    if re.fullmatch(r"[+-]?[0-9]+", value):
        digits: str = value.lstrip("+-").lstrip("0") or "0"
        if len(digits) <= 7:
            price: int = int(digits)
            if value.startswith("-"):
                price = -price
            if -8_388_608 <= price <= 8_388_607:
                return price
    raise CsvInputError(
        f"field {field!r} must be an integer from -8388608 to 8388607"
    )


def parse_product(values: dict[str, str], headers: CsvHeaders) -> Product:
    product_id: int = parse_id(values[headers.id], headers.id)
    price: int = parse_price(values[headers.price], headers.price)
    name: str = values[headers.name]
    image: str = values[headers.image_url]
    description: str = values[headers.description]
    metadata: dict[str, str] = {
        key: values[key] for key in METADATA_COLUMNS if key in values
    }
    varchar_fields: tuple[tuple[str, str], ...] = (
        (headers.name, name), (headers.image_url, image),
        *((key, metadata[key]) for key in METADATA_COLUMNS[:-1] if key in metadata),
    )
    for field, value in varchar_fields:
        if len(value) > 255:
            raise CsvInputError(f"field {field!r} exceeds 255 Unicode code points")
    if len(description.encode("utf-8")) > 65_535:
        raise CsvInputError(f"field {headers.description!r} exceeds 65535 UTF-8 bytes")
    if len(metadata.get("attributes", "").encode("utf-8")) > 65_535:
        raise CsvInputError("field 'attributes' exceeds 65535 UTF-8 bytes")

    return Product(product_id, name, price, image, description, **metadata)


def read_products(csv_path: Path, headers: CsvHeaders) -> list[Product]:
    mapped_headers: tuple[str, ...] = (
        headers.id, headers.name, headers.description, headers.image_url, headers.price
    )
    if len(set(mapped_headers)) != len(mapped_headers):
        raise CsvInputError(f"{csv_path}: required fields must map to distinct headers")

    csv.field_size_limit(sys.maxsize)
    record_number: int = 1
    products: list[Product] = []
    try:
        if not stat.S_ISREG(csv_path.stat().st_mode):
            raise CsvInputError(f"{csv_path}: expected a regular CSV file")
        with csv_path.open(encoding="utf-8-sig", errors="ignore", newline="") as source:
            reader: Iterator[list[str]] = csv.reader(source, strict=True)
            header: list[str] = next(reader, [])
            if not header or "" in header:
                raise CsvInputError("the header must contain only nonempty names")
            if len(set(header)) != len(header):
                raise CsvInputError("the header contains repeated names")
            missing: list[str] = [name for name in mapped_headers if name not in header]
            if missing:
                names: str = ", ".join(repr(name) for name in missing)
                raise CsvInputError(f"missing required header(s) {names}")

            record_number += 1
            for values in reader:
                if len(values) != len(header):
                    raise CsvInputError(
                        f"expected {len(header)} fields and found {len(values)}"
                    )
                products.append(parse_product(dict(zip(header, values)), headers))
                record_number += 1
    except (csv.Error, CsvInputError) as error:
        message: str = f"{csv_path}: CSV record {record_number}: {error}"
        raise CsvInputError(message) from error
    except OSError as error:
        raise CsvInputError(f"{csv_path}: {error.strerror}") from error

    return products


def sql_text(value: str) -> str:
    return f"CONVERT(X'{value.encode('utf-8').hex()}' USING utf8mb4)"


def build_batch(
    schema: str, guard: str, products: Sequence[Product], *, update: bool
) -> bytes:
    columns: tuple[str, ...] = REQUIRED_COLUMNS
    if products:
        columns += tuple(
            key for key in METADATA_COLUMNS if getattr(products[0], key) is not None
        )
    assignments: str = "id = id"
    if update:
        assignments = ", ".join(f"{key} = VALUES({key})" for key in columns[1:])
    placeholders: str = ", ".join("?" for _ in columns)
    statement: str = (
        f"INSERT INTO htzshop.products ({', '.join(columns)}) "
        f"VALUES ({placeholders}) ON DUPLICATE KEY UPDATE {assignments}"
    )
    batch: list[str] = [
        schema,
        f"SELECT '{SCHEMA_MARKER.decode('ascii')}';",
        guard,
        f"SELECT '{GUARD_MARKER.decode('ascii')}';",
        f"PREPARE import_product FROM '{statement}';",
    ]
    for product in products:
        values: list[str] = []
        for key in columns:
            value: int | str = getattr(product, key)
            values.append(f"{value:d}" if isinstance(value, int) else sql_text(value))
        batch.append(f"EXECUTE import_product USING {', '.join(values)};")

    batch.extend((
        "DEALLOCATE PREPARE import_product;",
        "COMMIT;",
        f"SELECT '{COMMIT_MARKER.decode('ascii')}';",
    ))
    return ("\n".join(batch) + "\n").encode("ascii")


def import_failure(result: subprocess.CompletedProcess[bytes]) -> ProductImportError:
    markers: list[bytes] = result.stdout.splitlines()
    match: re.Match[bytes] | None = re.search(
        rb"(?m)^ERROR ([0-9]+) \([A-Z0-9]+\)", result.stderr
    )
    code: str = match[1].decode("ascii") if match else ""
    suffix: str = f" (MariaDB error {code})" if code else ""
    if b"HTZSHOP_IMPORT_SECRET_ERROR" in result.stderr.splitlines():
        return ProductImportError(
            "Database authentication setup failed. Check the root credential."
        )
    if SCHEMA_MARKER not in markers:
        reason: str
        if code in {"1045", "1698"}:
            reason = "Database authentication failed. Check administrator credentials"
        elif not code or code in CONNECTION_ERROR_CODES:
            reason = (
                "Database connection failed. Check the running database and credentials"
            )
        else:
            reason = "Database schema initialization failed. Check the existing schema"
        return ProductImportError(f"{reason}{suffix}.")
    if GUARD_MARKER not in markers:
        return ProductImportError(
            f"Database schema validation failed{suffix}. "
            "Check the htzshop.products schema."
        )
    if COMMIT_MARKER in markers or not code or code in CONNECTION_ERROR_CODES:
        return ProductImportError(
            f"Database commit could not be confirmed{suffix}. "
            "Check the running database and rerun the same import."
        )
    return ProductImportError(
        f"Database write failed{suffix}. "
        "Check the schema or retry after concurrent writes finish."
    )


def import_products(
    products: Sequence[Product],
    *,
    update: bool,
    host: bool = False,
    defaults_file: Path | None = None,
) -> None:
    try:
        schema: str = (REPOSITORY / "migration/products.sql").read_text(
            encoding="ascii"
        )
        guard: str = (REPOSITORY / "migration/products_import_guard.sql").read_text(
            encoding="ascii"
        )
        launcher_path: Path = REPOSITORY / "scripts/csv_importer_client.sh"
        if host:
            command: list[str] = ["mariadb"]
            if defaults_file is not None:
                command.append(f"--defaults-file={defaults_file.resolve()}")
            command.extend((
                "--default-character-set=utf8mb4", "--batch", "--binary-mode",
                "--skip-reconnect", "--skip-column-names", "--unbuffered",
            ))
        else:
            launcher: str = launcher_path.read_text(encoding="ascii")
            command = ["docker", "compose", "exec", "-T", "db", "sh", "-c", launcher]
    except (OSError, UnicodeError) as error:
        raise ProductImportError(
            "Database import files could not be read. Check the checkout."
        ) from error

    try:
        result: subprocess.CompletedProcess[bytes] = subprocess.run(
            command,
            cwd=REPOSITORY,
            input=build_batch(schema, guard, products, update=update),
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise ProductImportError(
            "Could not launch the database import client. Check the local installation."
        ) from error

    if result.returncode != 0 or COMMIT_MARKER not in result.stdout.splitlines():
        raise import_failure(result)


def main(argv: Sequence[str] | None = None) -> int:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        prog="csv_importer.sh", description="Import products from a CSV file."
    )
    parser.add_argument(
        "--update", action="store_true", help="update products with existing IDs"
    )
    parser.add_argument("--host", action="store_true", help="use the host MariaDB client")
    parser.add_argument(
        "--defaults-file", type=Path, metavar="PATH",
        help="use this MariaDB client options file with --host",
    )
    defaults: CsvHeaders = CsvHeaders()
    for field in fields(defaults):
        flags: list[str] = [f"--{field.name.replace('_', '-')}"]
        if field.name == "image_url":
            flags.append("--image_url")
        default: str = getattr(defaults, field.name)
        parser.add_argument(
            *flags, default=default, metavar="HEADER", help=f"default: {default}"
        )
    parser.add_argument("csv_path", metavar="CSV_PATH", type=Path)
    args: argparse.Namespace = parser.parse_args(argv)
    if args.defaults_file is not None and not args.host:
        parser.error("--defaults-file requires --host")
    headers: CsvHeaders = CsvHeaders(
        args.id, args.name, args.description, args.image_url, args.price
    )

    try:
        products: list[Product] = read_products(args.csv_path, headers)
    except CsvInputError as error:
        print(error, file=sys.stderr)
        return 2

    try:
        import_products(
            products, update=args.update, host=args.host, defaults_file=args.defaults_file,
        )
    except ProductImportError as error:
        print(error, file=sys.stderr)
        return 1

    print(len(products))
    return 0


if __name__ == "__main__":
    sys.exit(main())
