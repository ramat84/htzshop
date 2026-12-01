from __future__ import annotations

import ast
import io
import re
import tokenize
import unittest
from pathlib import Path

from support import REPOSITORY, SERVICE_DIR

PACKAGE: Path = SERVICE_DIR / "llm_api"
TESTS: Path = REPOSITORY / "tests" / "llm-api"
MODULES: set[str] = {
    "__init__", "settings", "text", "messages", "errors", "limits", "client_address", "request_body",
    "request_log", "web_api", "llm", "actions", "candidates", "agent", "boundary", "app", "main",
}
IMPORTS: set[str] = {
    "array", "asyncio", "collections", "contextlib", "dataclasses", "datetime",
    "enum", "fastapi", "hashlib", "httpx2", "ipaddress", "itertools", "json", "llm_api", "logging", "math", "os",
    "re", "secrets", "starlette", "sys", "threading", "time", "typing", "unicodedata", "urllib", "uuid",
}
DOCUMENT: Path = REPOSITORY / "docs" / "code" / "llm-api.md"


def sources(*roots: Path) -> list[Path]:
    return sorted(path for root in roots for path in root.rglob("*.py"))


class SyntaxTests(unittest.TestCase):
    def test_every_python_file_compiles(self) -> None:
        for path in sources(PACKAGE, TESTS):
            with self.subTest(path=path):
                compile(path.read_bytes(), str(path), "exec")

    def test_service_holds_exactly_the_designed_files(self) -> None:
        found: set[str] = {
            str(path.relative_to(SERVICE_DIR)) for path in SERVICE_DIR.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        }
        self.assertEqual(found, {f"llm_api/{name}.py" for name in MODULES} | {"requirements.txt", "serve.sh"})

    def test_names_follow_pep8(self) -> None:
        for path in sources(PACKAGE):
            for node in ast.walk(ast.parse(path.read_text("utf-8"))):
                if isinstance(node, ast.ClassDef):
                    self.assertRegex(node.name, r"^_?[A-Z][A-Za-z0-9]*$", path)
                elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    self.assertRegex(node.name, r"^(__[a-z]+__|_?[a-z][a-z0-9_]*)$", path)

    def test_functions_have_typed_parameters_and_returns(self) -> None:
        for path in sources(PACKAGE):
            for node in ast.walk(ast.parse(path.read_text("utf-8"))):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    self.assertIsNotNone(node.returns, f"{path}:{node.lineno}")
                    for item in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                        if item.arg != "self":
                            self.assertIsNotNone(item.annotation, f"{path}:{node.lineno} {item.arg}")

    def test_no_docstrings_or_comments(self) -> None:
        for path in sources(PACKAGE, TESTS):
            text: str = path.read_text("utf-8")
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                    self.assertIsNone(ast.get_docstring(node), path)
            comments: list[str] = [
                token.string for token in tokenize.generate_tokens(io.StringIO(text).readline)
                if token.type == tokenize.COMMENT
            ]
            self.assertEqual(comments, [], path)

    def test_imports_are_allowed_and_used(self) -> None:
        for path in sources(PACKAGE):
            text: str = path.read_text("utf-8")
            for node in ast.walk(ast.parse(text)):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    self.assertTrue({alias.name.split(".")[0] for alias in node.names} <= IMPORTS, path)
                    names = [alias.asname or alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    self.assertIn((node.module or "").split(".")[0], IMPORTS, path)
                    names = [alias.asname or alias.name for alias in node.names]
                for name in names:
                    self.assertGreater(len(re.findall(rf"\b{name}\b", text)), 1, f"{path} {name}")

    def test_requirements_are_hashed_and_match_the_container(self) -> None:
        pattern: str = r"^([a-z0-9-]+==[^ ]+) \\\n((?:    --hash=sha256:[0-9a-f]{64}(?: \\)?\n)+)"
        entries: dict[str, str] = dict(re.findall(pattern, (SERVICE_DIR / "requirements.txt").read_text(), re.M))
        container: str = (REPOSITORY / "docker" / "llm-api" / "requirements.txt").read_text()
        expected: dict[str, str] = dict(re.findall(pattern, container + "\n", re.M))
        self.assertEqual(len(entries), 17)
        self.assertEqual(entries, expected)
        self.assertNotRegex(container, r"(?im)^(boto3|botocore)==")

    def test_no_secret_or_second_package_definition(self) -> None:
        for path in SERVICE_DIR.rglob("*"):
            self.assertNotIn(path.name, ("pyproject.toml", "uv.lock", ".env"))
            if path.suffix in (".py", ".txt"):
                self.assertNotRegex(path.read_text("utf-8"), r"AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY", path)

    def test_documentation_uses_uv_and_no_pip_or_venv(self) -> None:
        text: str = DOCUMENT.read_text("utf-8")
        commands: str = "\n".join(re.findall(r"```(?:bash|sh)\n(.*?)```", text, re.S))
        self.assertIn("./services/llm-api/serve.sh dev", text)
        launcher: str = (SERVICE_DIR / "serve.sh").read_text("utf-8")
        self.assertIn("uv pip sync", launcher)
        self.assertIn("--require-hashes", launcher)
        self.assertIn("uv venv", launcher)
        self.assertNotRegex(commands, r"(?<!uv )\bpip install|-m venv|-m pip")
