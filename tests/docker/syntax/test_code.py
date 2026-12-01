from __future__ import annotations

import ast
import unittest

from syntax import helpers


class DockerPythonSyntaxTests(unittest.TestCase):
    def test_docker_python_probe_and_qa_sources_parse(self) -> None:
        files = ["docker/common/check-http"]
        files += [name for name in helpers.files_under("tests/docker") if name.endswith(".py")]
        for name in files:
            with self.subTest(file=name):
                ast.parse(helpers.read(name), filename=name)
