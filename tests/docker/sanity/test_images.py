from __future__ import annotations

import gzip
import importlib
import json
import subprocess
import tarfile
import unittest
from collections.abc import Callable
from subprocess import CompletedProcess
from typing import IO, Any, Final

import support
from sanity import harness

CHUNK_SIZE: Final[int] = 1024 * 1024
SECOND: Final[int] = 1_000_000_000
GZIP_MAGIC: Final[bytes] = b"\x1f\x8b"
ZSTD_MAGIC: Final[bytes] = b"\x28\xb5\x2f\xfd"

stack: harness.CheckoutStack
images: dict[str, str]


def setUpModule() -> None:
    global stack, images
    stack = harness.CheckoutStack()
    unittest.addModuleCleanup(stack.destroy)
    stack.create_secret()
    built: CompletedProcess[str] = stack.compose("build", timeout=900)
    if built.returncode != 0:
        message: str = f"expected the build to succeed:\n{built.stderr[-4000:]}"
        raise AssertionError(message.replace(stack.secret, "<secret>"))
    images = harness.image_names(stack)


def inspect_image(service: str) -> dict[str, Any]:
    result: CompletedProcess[str] = support.run(
        ["docker", "image", "inspect", images[service]], check=True
    )
    details: dict[str, Any] = json.loads(result.stdout)[0]
    return details


def list_in_image(service: str, directory: str) -> CompletedProcess[str]:
    name: str = f"{stack.project}-image-{service}"
    unittest.addModuleCleanup(support.run, ["docker", "rm", "--force", name])
    return support.run(
        [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--runtime",
            stack.runtime,
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--entrypoint",
            "find",
            images[service],
            directory,
            "-mindepth",
            "1",
        ]
    )


def contains(stream: IO[bytes], needles: dict[str, bytes]) -> tuple[set[str], int]:
    found: set[str] = set()
    longest: int = max(len(needle) for needle in needles.values())
    tail: bytes = b""
    total: int = 0
    while chunk := stream.read(CHUNK_SIZE):
        window: bytes = tail + chunk
        found.update(label for label, needle in needles.items() if needle in window)
        tail = window[-longest:]
        total += len(chunk)
    return found, total


class Replayed:
    def __init__(self, head: bytes, rest: IO[bytes]) -> None:
        self.head: bytes = head
        self.rest: IO[bytes] = rest

    def read(self, size: int = -1) -> bytes:
        if not self.head:
            return self.rest.read(size)
        if size < 0:
            data: bytes = self.head + self.rest.read()
            self.head = b""
            return data
        taken: bytes = self.head[:size]
        self.head = self.head[size:]
        return taken


def decompressed(member: IO[bytes]) -> Any:
    head: bytes = member.read(4)
    source: Replayed = Replayed(head, member)
    if head.startswith(GZIP_MAGIC):
        return gzip.GzipFile(fileobj=source, mode="rb")
    if head == ZSTD_MAGIC:
        opener: Callable[..., Any] = importlib.import_module("compression.zstd").ZstdFile
        return opener(source, mode="rb")
    return source


def search_export(image: str, needles: dict[str, bytes]) -> tuple[set[str], int]:
    found: set[str] = set()
    total: int = 0
    with subprocess.Popen(
        ["docker", "image", "save", image],
        env=support.clean_environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as export:
        assert export.stdout is not None
        with tarfile.open(fileobj=export.stdout, mode="r|") as archive:
            for member in archive:
                content: IO[bytes] | None = (
                    archive.extractfile(member) if member.isfile() else None
                )
                if content is None:
                    continue
                labels, size = contains(decompressed(content), needles)
                found.update(labels)
                total += size
        export.stdout.read()
    if export.returncode != 0:
        raise AssertionError(
            f"expected docker image save of {image} to exit 0, got {export.returncode}"
        )
    return found, total


class ImageDirectoryTest(unittest.TestCase):
    def assert_listing(self, service: str, directory: str, expected: list[str]) -> None:
        result: CompletedProcess[str] = list_in_image(service, directory)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertEqual(result.stdout.split(), expected)

    def test_web_image_holds_only_an_empty_web_directory(self) -> None:
        self.assert_listing("web", "/srv/app", ["/srv/app/public"])

    def test_other_images_have_an_empty_code_directory(self) -> None:
        for service in ("db", "website-api", "llm-api", "aws-emulator"):
            with self.subTest(service=service):
                self.assert_listing(service, "/srv/app", [])

    def test_db_image_has_an_empty_database_init_directory(self) -> None:
        self.assert_listing("db", "/docker-entrypoint-initdb.d", [])


class ImageConfigurationTest(unittest.TestCase):
    def test_image_health_check_reads_only_process_or_listen_state(self) -> None:
        for service, (command, start_period) in harness.HEALTH_CHECKS.items():
            with self.subTest(service=service):
                check: dict[str, Any] = inspect_image(service)["Config"]["Healthcheck"]
                self.assertEqual(check["Test"], ["CMD-SHELL", command])
                self.assertEqual(check["Interval"], 5 * SECOND)
                self.assertEqual(check["Timeout"], 3 * SECOND)
                self.assertEqual(check["StartPeriod"], start_period * SECOND)
                self.assertEqual(check["Retries"], 12)

    def test_listen_check_script_opens_no_connection_and_sends_no_query(self) -> None:
        name: str = f"{stack.project}-image-script"
        unittest.addModuleCleanup(support.run, ["docker", "rm", "--force", name])
        for service in ("web", "db", "aws-emulator"):
            with self.subTest(service=service):
                script: str = support.run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--name",
                        name,
                        "--runtime",
                        stack.runtime,
                        "--network",
                        "none",
                        "--entrypoint",
                        "cat",
                        images[service],
                        "/usr/local/bin/check-listening",
                    ],
                    check=True,
                ).stdout
                self.assertIn("/proc/net/tcp", script)
                self.assertNotRegex(
                    script,
                    r"/dev/(tcp|udp)|\b(nc|curl|wget|mariadb|mysql|mysqladmin|php|"
                    r"python|healthcheck\.sh)\b",
                )

    def test_db_image_environment_restricts_root_to_local(self) -> None:
        environment: dict[str, str] = dict(
            entry.split("=", 1) for entry in inspect_image("db")["Config"]["Env"]
        )
        self.assertEqual(environment.get("MARIADB_ROOT_HOST"), "localhost")
        forbidden: list[str] = sorted(
            name
            for name in environment
            if name.startswith(("MARIADB_", "MYSQL_"))
            and name.endswith(("PASSWORD", "_USER", "_DATABASE", "PASSWORD_HASH"))
        )
        self.assertEqual(forbidden, [])


class ImageSecretTest(unittest.TestCase):
    def test_secret_file_sits_inside_the_build_context_directory(self) -> None:
        secret_file: str = "secrets/db_root_password"
        self.assertTrue((stack.checkout / secret_file).is_file())

    def test_image_history_does_not_contain_the_secret(self) -> None:
        sources: list[tuple[str, str]] = []
        for service, image in images.items():
            history: str = support.run(
                ["docker", "history", "--no-trunc", "--format", "{{json .}}", image],
                check=True,
            ).stdout
            self.assertIn("CreatedBy", history)
            sources.append((f"history of {service}", history))
            details: str = json.dumps(inspect_image(service))
            sources.append((f"inspect of {service}", details))
        self.assertEqual(harness.leaking_sources(stack.secret, sources), [])

    def test_image_export_does_not_contain_the_secret(self) -> None:
        marker: bytes = (
            support.REPOSITORY / "docker/common/check-listening"
        ).read_bytes()
        needles: dict[str, bytes] = {
            "secret": stack.secret.encode("ascii"),
            "known file": marker,
        }
        for service, image in images.items():
            with self.subTest(service=service):
                found, size = search_export(image, needles)
                self.assertGreater(size, CHUNK_SIZE, "expected layer content")
                self.assertEqual(
                    sorted(found),
                    ["known file"],
                    f"expected only the known file in the export of {service}",
                )
