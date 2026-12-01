from __future__ import annotations

import json
import unittest

from tests.shop.support import SRC_DIR, run_cmd


SERVER_QUERY: str = r"""
require 'src/routing/QueryNormalizer.php';
use Ramat\Htzshop\Routing\QueryNormalizer;
echo json_encode(QueryNormalizer::normalize($argv[1]), JSON_THROW_ON_ERROR);
"""

CLIENT_QUERY: str = """
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync('src/query.ts', 'utf8');
const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { buildSearchUrl } = await import(
    'data:text/javascript;base64,' + Buffer.from(outputText).toString('base64')
);
console.log(JSON.stringify(buildSearchUrl('', process.argv[1])));
"""


class QueryNormalizationParityTests(unittest.TestCase):
    def test_next_line_whitespace_is_removed_in_the_client_url_and_server_query(self) -> None:
        # U+0085 NEXT LINE belongs to the Unicode White_Space property.
        self.assert_normalized_query("\u0085Coffee\u0085", "Coffee", "/search/Coffee")

    def test_zero_width_no_break_space_is_preserved_by_client_and_server(self) -> None:
        self.assert_normalized_query(
            "\ufeffCoffee\ufeff", "\ufeffCoffee\ufeff", "/search/%EF%BB%BFCoffee%EF%BB%BF"
        )

    def assert_normalized_query(self, query: str, normalized: str, url: str) -> None:
        server = run_cmd(["php", "-r", SERVER_QUERY, "--", query])
        client = run_cmd(
            ["node", "--input-type=module", "-e", CLIENT_QUERY, "--", query],
            cwd=SRC_DIR / "react",
        )
        self.assertEqual(server.returncode, 0, server.stderr)
        self.assertEqual(client.returncode, 0, client.stderr)
        self.assertEqual(json.loads(server.stdout), normalized)
        self.assertEqual(json.loads(client.stdout), url)
