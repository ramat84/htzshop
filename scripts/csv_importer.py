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
INSERT_SQL = (
    "INSERT INTO htzshop.products (id, name, price, image, description) "
    "VALUES (?, ?, ?, ?, ?) ON DUPLICATE KEY UPDATE "
)
INSERT_ONLY_SQL = INSERT_SQL + "id = id"
UPDATE_SQL = INSERT_SQL + (
    "name = VALUES(name), price = VALUES(price), image = VALUES(image), "
    "description = VALUES(description)"
)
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
    for field, value in ((headers.name, name), (headers.image_url, image)):
        if len(value) > 255:
            raise CsvInputError(f"field {field!r} exceeds 255 Unicode code points")
    if len(description.encode("utf-8")) > 65_535:
        raise CsvInputError(f"field {headers.description!r} exceeds 65535 UTF-8 bytes")

    return Product(product_id, name, price, image, description)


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
    statement: str = UPDATE_SQL if update else INSERT_ONLY_SQL
    batch: list[str] = [
        schema,
        f"SELECT '{SCHEMA_MARKER.decode('ascii')}';",
        guard,
        f"SELECT '{GUARD_MARKER.decode('ascii')}';",
        f"PREPARE import_product FROM '{statement}';",
    ]
    for product in products:
        batch.append(
            f"EXECUTE import_product USING {product.id:d}, {sql_text(product.name)}, "
            f"{product.price:d}, {sql_text(product.image)}, "
            f"{sql_text(product.description)};"
        )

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
            "Database authentication setup failed. Check the mounted root secret."
        )
    if SCHEMA_MARKER not in markers:
        reason: str
        if code in {"1045", "1698"}:
            reason = "Database authentication failed. Check the mounted root secret"
        elif not code or code in CONNECTION_ERROR_CODES:
            reason = (
                "Database connection failed. Check the running Compose project "
                "and mounted root secret"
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
            "Check the running Compose project and rerun the same import."
        )
    return ProductImportError(
        f"Database write failed{suffix}. "
        "Check the schema or retry after concurrent writes finish."
    )


def import_products(products: Sequence[Product], *, update: bool) -> None:
    try:
        schema: str = (REPOSITORY / "migration/products.sql").read_text(
            encoding="ascii"
        )
        guard: str = (REPOSITORY / "migration/products_import_guard.sql").read_text(
            encoding="ascii"
        )
        launcher: str = (REPOSITORY / "scripts/csv_importer_client.sh").read_text(
            encoding="ascii"
        )
    except (OSError, UnicodeError) as error:
        raise ProductImportError(
            "Database import files could not be read. Check the checkout."
        ) from error

    try:
        result: subprocess.CompletedProcess[bytes] = subprocess.run(
            ["docker", "compose", "exec", "-T", "db", "sh", "-c", launcher],
            cwd=REPOSITORY,
            input=build_batch(schema, guard, products, update=update),
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise ProductImportError(
            "Could not launch Docker Compose. Check the Docker installation."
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
    headers: CsvHeaders = CsvHeaders(
        args.id, args.name, args.description, args.image_url, args.price
    )

    try:
        products: list[Product] = read_products(args.csv_path, headers)
    except CsvInputError as error:
        print(error, file=sys.stderr)
        return 2

    try:
        import_products(products, update=args.update)
    except ProductImportError as error:
        print(error, file=sys.stderr)
        return 1

    print(len(products))
    return 0


if __name__ == "__main__":
    sys.exit(main())
