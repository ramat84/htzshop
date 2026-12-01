from __future__ import annotations

import re
import unittest

import support
from syntax import helpers


class BuildFileTests(unittest.TestCase):
    def test_external_images_are_pinned_and_runtime_targets_exist(self) -> None:
        bases = helpers.pinned_bases()
        self.assertEqual({"PHP_IMAGE", "PYTHON_IMAGE", "MARIADB_IMAGE"}, set(bases))
        for image in bases.values():
            self.assertRegex(image, r":[^@]+@sha256:[0-9a-f]{64}$")
        stages = {instruction.stage for instruction in helpers.dockerfile_instructions()}
        self.assertLessEqual(set(support.SERVICES), stages)

    def test_python_container_and_standalone_share_hashed_llm_dependencies(self) -> None:
        relative_path = "services/llm-api/requirements.txt"
        lockfile = helpers.read(relative_path)
        self.assertEqual(lockfile, helpers.read("docker/llm-api/requirements.txt"))
        for dependency in lockfile.strip().split("\n"):
            if dependency and not dependency[0].isspace():
                self.assertRegex(dependency, r"^[\w-]+==[\d.]+")
        dockerfile = helpers.read("Dockerfile")
        self.assertIn("--require-hashes", dockerfile)
        self.assertRegex(dockerfile, r"uv sync --locked\b")

    def test_build_context_allows_runtime_files_and_excludes_raw_inputs(self) -> None:
        ignore = helpers.read(".dockerignore").splitlines()
        self.assertEqual("**", ignore[0])
        allow = {line[1:] for line in ignore if line.startswith("!")}
        self.assertLessEqual({
            "docker/common/check-http", "migration/products.sql", "src/index.php",
            "src/public/assets/app.js", "src/product_api/uv.lock",
        }, allow)
        forbidden = re.compile(r"env|secrets|\.csv|node_modules|\.venv")
        self.assertFalse({pattern for pattern in allow if forbidden.search(pattern)})

    def test_dockerfile_has_no_build_secret_values_or_remote_adds(self) -> None:
        sensitive = re.compile(r"(?i)(password|secret|api_key|token)")
        for instruction in helpers.dockerfile_instructions():
            with self.subTest(stage=instruction.stage, keyword=instruction.keyword):
                self.assertNotEqual("ADD", instruction.keyword)
                if instruction.keyword in {"ARG", "ENV"}:
                    self.assertIsNone(sensitive.search(instruction.arguments))

    def test_runtime_targets_expose_only_their_service_ports(self) -> None:
        exposed = {
            instruction.stage: instruction.arguments
            for instruction in helpers.dockerfile_instructions()
            if instruction.keyword == "EXPOSE"
        }
        self.assertEqual({"web": "8080", "website-api": "8080", "llm-api": "8000"}, exposed)

    def test_sandbox_template_is_pinned_by_digest(self) -> None:
        default = helpers.rendered(dev=False)["x-settings"]["sandbox_template"]
        self.assertRegex(default, r"^docker\.io/sbx/[^@]+@sha256:[0-9a-f]{64}$")
