import unittest

from tests.shop.support import SRC_DIR, TESTS_SHOP_DIR, run_cmd


def source_files(directory, extension):
    return sorted(path for path in directory.rglob(extension) if "node_modules" not in path.parts)


class ShopSyntaxTest(unittest.TestCase):
    def test_php_sources_pass_lint(self):
        files = source_files(SRC_DIR, "*.php")
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path):
                result = run_cmd(["php", "-l", str(path)])
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_python_tests_compile(self):
        for path in source_files(TESTS_SHOP_DIR, "*.py"):
            with self.subTest(path=path):
                compile(path.read_bytes(), str(path), "exec")

    def test_frontend_passes_strict_typecheck(self):
        result = run_cmd(["npm", "run", "typecheck"], cwd=SRC_DIR / "react")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
