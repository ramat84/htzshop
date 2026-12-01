import csv
import errno
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock, patch

from scripts import csv_importer


HEADERS: tuple[str, ...] = (
    "id", "name", "description", "image_url", "price"
)
ROW: tuple[str, ...] = ("P0001", "name", "description", "image", "10")


class CsvFixture(unittest.TestCase):
    def setUp(self) -> None:
        directory: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path: Path = Path(directory.name) / "products.csv"

    def write_rows(self, *rows: tuple[str, ...]) -> None:
        with self.path.open("w", encoding="utf-8", newline="") as fixture:
            csv.writer(fixture).writerows(rows)

    def read(self) -> list[csv_importer.Product]:
        previous_limit: int = csv.field_size_limit()
        try:
            return csv_importer.read_products(self.path, csv_importer.CsvHeaders())
        finally:
            csv.field_size_limit(previous_limit)


class ReadProductsTests(CsvFixture):
    def test_bom_and_malformed_utf8_preserve_quoted_multilingual_text(self) -> None:
        source: str = (
            '\ufeffid,name,description,image_url,price,ignored\r\n'
            'P0-1," 商品, ""שם"" ","سطر\r\nsecond",photo§.png, +0010 ,ignored\r\n'
        )
        self.path.write_bytes(source.encode().replace("§".encode(), b"\xff"))

        self.assertEqual(
            self.read(),
            [csv_importer.Product(1, ' 商品, "שם" ', 10, "photo.png", "سطر\r\nsecond")],
        )

    def test_signed_numeric_limits_and_long_leading_zeroes_are_accepted(self) -> None:
        zeroes: str = "0" * 5000
        self.write_rows(
            HEADERS,
            (f"P{zeroes}1", "", "", "", f"-{zeroes}8388608"),
            ("B2-147-483-647", "", "", "", "+8388607"),
            ("٠P2٢", "", "", "", "-0000"),
        )

        self.assertEqual(
            [(product.id, product.price) for product in self.read()],
            [(1, -8_388_608), (2_147_483_647, 8_388_607), (2, 0)],
        )

    def test_text_limits_accept_utf8_code_point_and_byte_boundaries(self) -> None:
        name: str = "𐐀" * 255
        image: str = "界" * 255
        description: str = "𐐀" * 16_383 + "界"
        self.write_rows(HEADERS, ("1", name, description, image, "0"))

        self.assertEqual(
            self.read(),
            [csv_importer.Product(1, name, 0, image, description)],
        )

    def test_large_ignored_column_and_duplicate_ids_preserve_record_order(self) -> None:
        self.write_rows(
            (*HEADERS, "extra"),
            (*ROW, "z" * 150_000),
            ("X1", "replacement", "", "", "11", ""),
        )

        self.assertEqual(
            self.read(),
            [
                csv_importer.Product(1, "name", 10, "image", "description"),
                csv_importer.Product(1, "replacement", 11, "", ""),
            ],
        )

    def test_invalid_field_values_name_the_record_field_and_bound(self) -> None:
        cases: tuple[tuple[int, str, str], ...] = (
            (0, "", "2147483647"),
            (0, "é١２", "2147483647"),
            (0, "P000", "2147483647"),
            (0, "2147483648", "2147483647"),
            (0, "9" * 5000, "2147483647"),
            (1, "界" * 256, "255"),
            (2, "𐐀" * 16_384, "65535"),
            (3, "界" * 256, "255"),
            (4, "", "8388607"),
            (4, "١", "8388607"),
            (4, "1_000", "8388607"),
            (4, "1.0", "8388607"),
            (4, "1e2", "8388607"),
            (4, "-8388609", "8388607"),
            (4, "8388608", "8388607"),
            (4, "9" * 5000, "8388607"),
        )
        for index, value, bound in cases:
            field: str = HEADERS[index]
            with self.subTest(field=field, value=value[:24], length=len(value)):
                values: list[str] = list(ROW)
                values[index] = value
                self.write_rows(HEADERS, ROW, tuple(values))

                with self.assertRaises(csv_importer.CsvInputError) as error:
                    self.read()

                message: str = str(error.exception)
                self.assertIn(str(self.path), message)
                self.assertIn("record 3", message.lower())
                self.assertIn(field, message)
                self.assertIn(bound, message)

    def test_invalid_headers_identify_the_first_record(self) -> None:
        cases: tuple[tuple[tuple[str, ...], str], ...] = (
            ((), "header"),
            ((*HEADERS[:-1], "Price"), "price"),
            ((*HEADERS, "extra", "extra"), "repeat"),
            ((*HEADERS, ""), "empty"),
        )
        for header, reason in cases:
            with self.subTest(header=header):
                self.write_rows(header)

                with self.assertRaises(csv_importer.CsvInputError) as error:
                    self.read()

                message: str = str(error.exception).lower()
                self.assertIn("record 1", message)
                self.assertIn(reason, message)

    def test_malformed_rows_identify_the_csv_record_after_embedded_newlines(self) -> None:
        header: str = ",".join(HEADERS)
        prior_row: str = '1,name,"line one\r\nline two",image,1'
        bad_rows: tuple[str, ...] = (
            "2,name,description,image",
            "2,name,description,image,5,extra",
            '2,"missing closing quote',
            '2,"bad"quote,description,image,5',
        )
        for bad_row in bad_rows:
            with self.subTest(bad_row=bad_row):
                self.path.write_bytes(
                    f"{header}\r\n{prior_row}\r\n{bad_row}\r\n".encode()
                )

                with self.assertRaises(csv_importer.CsvInputError) as error:
                    self.read()

                message: str = str(error.exception)
                self.assertIn(str(self.path), message)
                self.assertIn("record 3", message.lower())


class MainTests(CsvFixture):
    def run_main(self, *args: str) -> tuple[int, str, str]:
        stdout: io.StringIO = io.StringIO()
        stderr: io.StringIO = io.StringIO()
        previous_limit: int = csv.field_size_limit()
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                try:
                    status: int = csv_importer.main(args)
                except SystemExit as error:
                    status = int(error.code)
        finally:
            csv.field_size_limit(previous_limit)
        return status, stdout.getvalue(), stderr.getvalue()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_mapped_headers_and_image_aliases_validate_before_transport(
        self, docker: MagicMock
    ) -> None:
        self.write_rows(
            ("productID", "Title", "Details", "Photo", "Amount"), ROW, ROW
        )
        docker.return_value = CompletedProcess(
            args=[], returncode=0, stdout=b"HTZSHOP_IMPORT_COMMITTED\n", stderr=b""
        )
        for image_option in ("--image-url", "--image_url"):
            with self.subTest(image_option=image_option):
                docker.reset_mock()

                result: tuple[int, str, str] = self.run_main(
                    "--update", "--id", "productID", "--name", "Title",
                    "--description", "Details", image_option, "Photo",
                    "--price", "Amount", str(self.path),
                )

                self.assertEqual(result, (0, "2\n", ""))
                docker.assert_called_once()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_header_only_import_checks_schema_and_reports_zero(
        self, docker: MagicMock
    ) -> None:
        self.write_rows(HEADERS)
        docker.return_value = CompletedProcess(
            args=[], returncode=0, stdout=b"HTZSHOP_IMPORT_COMMITTED\n", stderr=b""
        )

        self.assertEqual(self.run_main(str(self.path)), (0, "0\n", ""))
        docker.assert_called_once()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_missing_path_argument_or_file_and_directory_fail_before_transport(
        self, docker: MagicMock
    ) -> None:
        cases: tuple[tuple[tuple[str, ...], str], ...] = (
            ((), "CSV_PATH"),
            ((str(self.path),), str(self.path)),
            ((str(self.path.parent),), "regular"),
        )
        for args, diagnostic in cases:
            with self.subTest(args=args):
                status, stdout, stderr = self.run_main(*args)

                self.assertEqual((status, stdout), (2, ""))
                self.assertIn(diagnostic, stderr)
                docker.assert_not_called()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_permission_denied_identifies_the_path_and_prevents_transport(
        self, docker: MagicMock
    ) -> None:
        self.write_rows(HEADERS, ROW)
        denial = PermissionError(errno.EACCES, "Permission denied", str(self.path))

        with patch.object(Path, "open", side_effect=denial):
            status, stdout, stderr = self.run_main(str(self.path))

        self.assertEqual((status, stdout), (2, ""))
        self.assertIn(str(self.path), stderr)
        self.assertIn("Permission denied", stderr)
        docker.assert_not_called()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_invalid_later_duplicate_prevents_any_transport(
        self, docker: MagicMock
    ) -> None:
        self.write_rows(HEADERS, ROW, ("1", "name", "", "", ""))
        for options in ((), ("--update",)):
            with self.subTest(options=options):
                status, stdout, stderr = self.run_main(*options, str(self.path))

                self.assertEqual((status, stdout), (2, ""))
                self.assertIn("record 3", stderr.lower())
                self.assertIn("price", stderr)
                docker.assert_not_called()

    @patch("scripts.csv_importer.subprocess.run", autospec=True)
    def test_repeated_required_mapping_fails_before_transport(
        self, docker: MagicMock
    ) -> None:
        self.write_rows(HEADERS, ROW)

        status, stdout, stderr = self.run_main("--name", "id", str(self.path))

        self.assertEqual((status, stdout), (2, ""))
        self.assertIn(str(self.path), stderr)
        self.assertIn("distinct", stderr.lower())
        docker.assert_not_called()
