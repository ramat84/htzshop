from __future__ import annotations

import ast
import io
import re
import tokenize
import unittest
from collections.abc import Iterator
from typing import Final

from syntax import helpers

PHP_SUFFIXES: Final[tuple[str, ...]] = (".php", ".phtml", ".phar", ".phps", ".inc")
PYTHON_SUFFIXES: Final[tuple[str, ...]] = (".py", ".pyw", ".pyc", ".pyo", ".pyz")
INHERITED_ATTRIBUTES: Final[frozenset[str]] = frozenset({"maxDiff", "longMessage"})
SOURCE_MARKERS: Final[re.Pattern[str]] = re.compile(
    r"\A(?:#![^\n]*(?:python|php)|<\?php)|^<\?(?:php|=)", re.MULTILINE
)
Scope = ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef


def application_files() -> list[str]:
    return [name for name in helpers.task_files() if not name.startswith("tests/")]


def test_sources() -> list[str]:
    return [name for name in helpers.files_under("tests/docker") if name.endswith(".py")]


def parsed_sources() -> Iterator[tuple[str, ast.Module]]:
    name: str
    for name in test_sources():
        yield name, ast.parse(helpers.read(name), filename=name)


def scopes(tree: ast.Module) -> Iterator[Scope]:
    yield tree
    node: ast.AST
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def own_nodes(scope: Scope) -> Iterator[ast.AST]:
    pending: list[ast.AST] = list(scope.body)
    while pending:
        node: ast.AST = pending.pop()
        yield node
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            pending.extend(ast.iter_child_nodes(node))


def arguments_of(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    signature: ast.arguments = function.args
    optional: list[ast.arg | None] = [signature.vararg, signature.kwarg]
    return [
        *signature.posonlyargs,
        *signature.args,
        *signature.kwonlyargs,
        *[argument for argument in optional if argument is not None],
    ]


def untyped_variables(scope: Scope) -> list[tuple[int, str]]:
    declared: set[str] = set(INHERITED_ATTRIBUTES if isinstance(scope, ast.ClassDef) else ())
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
        declared.update(argument.arg for argument in arguments_of(scope))
    assigned: list[tuple[int, str]] = []
    node: ast.AST
    for node in own_nodes(scope):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            declared.add(node.target.id)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
        elif isinstance(node, ast.Assign):
            assigned.extend(
                (node.lineno, target.id)
                for target in node.targets
                if isinstance(target, ast.Name)
            )
    return [(line, name) for line, name in assigned if name not in declared]


class ApplicationCodeTest(unittest.TestCase):
    def test_task_files_contain_no_php_file(self) -> None:
        found: list[str] = [
            name for name in helpers.task_files() if name.lower().endswith(PHP_SUFFIXES)
        ]
        self.assertEqual([], found, "expected no PHP code in this task, so nothing to lint")

    def test_task_application_files_contain_no_python_file(self) -> None:
        found: list[str] = [
            name for name in application_files() if name.lower().endswith(PYTHON_SUFFIXES)
        ]
        self.assertEqual([], found, "expected no Python file outside the host-side tests")

    def test_task_application_files_contain_no_disguised_php_or_python_source(self) -> None:
        found: list[str] = [
            name
            for name in application_files()
            if not name.startswith("docs/") and SOURCE_MARKERS.search(helpers.read(name))
        ]
        self.assertEqual([], found, "expected no PHP open tag or PHP/Python shebang")

    def test_build_and_start_files_generate_no_php_or_python_file(self) -> None:
        generator: re.Pattern[str] = re.compile(r"(?:>|\btee\b|\btouch\b)[^\n;|&]*\.(?:php|py)\b")
        name: str
        for name in application_files():
            if name.startswith("docs/"):
                continue
            with self.subTest(file=name):
                self.assertEqual([], generator.findall(helpers.read(name)))


class PythonTestCodeTest(unittest.TestCase):
    def test_test_sources_exist(self) -> None:
        self.assertIn("tests/docker/support.py", test_sources())

    def test_each_python_test_file_compiles_without_warnings(self) -> None:
        name: str
        for name in test_sources():
            with self.subTest(file=name):
                compile(helpers.read(name), name, "exec", dont_inherit=True, optimize=0)

    def test_each_python_test_file_has_no_docstring(self) -> None:
        name: str
        tree: ast.Module
        for name, tree in parsed_sources():
            with self.subTest(file=name):
                documented: list[str] = [
                    getattr(scope, "name", "module")
                    for scope in scopes(tree)
                    if ast.get_docstring(scope) is not None
                ]
                self.assertEqual([], documented)

    def test_each_python_test_file_has_no_comment(self) -> None:
        name: str
        for name in test_sources():
            with self.subTest(file=name):
                source: io.StringIO = io.StringIO(helpers.read(name))
                comments: list[str] = [
                    f"line {token.start[0]}: {token.string}"
                    for token in tokenize.generate_tokens(source.readline)
                    if token.type == tokenize.COMMENT
                ]
                self.assertEqual([], comments)

    def test_each_function_in_the_tests_types_parameters_and_return(self) -> None:
        name: str
        tree: ast.Module
        for name, tree in parsed_sources():
            with self.subTest(file=name):
                untyped: list[str] = []
                node: ast.AST
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if node.returns is None:
                        untyped.append(f"line {node.lineno}: return of {node.name}")
                    untyped.extend(
                        f"line {node.lineno}: parameter {argument.arg} of {node.name}"
                        for argument in arguments_of(node)
                        if argument.annotation is None and argument.arg not in ("self", "cls")
                    )
                self.assertEqual([], untyped)

    def test_each_assigned_variable_in_the_tests_is_typed(self) -> None:
        name: str
        tree: ast.Module
        for name, tree in parsed_sources():
            with self.subTest(file=name):
                untyped: list[str] = [
                    f"line {line}: {variable}"
                    for scope in scopes(tree)
                    for line, variable in untyped_variables(scope)
                    if not (isinstance(scope, ast.Module) and variable[:1].isupper())
                ]
                self.assertEqual([], untyped)
