import json
import unittest

from product_api.contracts import ApiRejection
from product_api.query import decode_query, filter_query


class DecodeQueryTests(unittest.TestCase):
    def test_decoded_query_preserves_text_at_character_limit(self) -> None:
        query: str = "מ界🚲 " * 64
        body: bytes = json.dumps({"q": query}).encode("utf-8")

        self.assertEqual(decode_query(body, max_chars=256), query)

    def test_decoded_query_over_limit_is_rejected_before_filtering(self) -> None:
        body: bytes = json.dumps({"q": "-" * 257}).encode("utf-8")

        with self.assertRaises(ApiRejection) as rejection:
            decode_query(body, max_chars=256)
        self.assertEqual(rejection.exception.status_code, 422)

    def test_empty_string_is_accepted_by_decoder(self) -> None:
        self.assertEqual(decode_query(b'{"q":""}', max_chars=256), "")

    def test_invalid_search_bodies_are_rejected_as_bad_requests(self) -> None:
        cases: dict[str, bytes] = {
            "empty body": b"",
            "unfinished JSON": b'{"q":',
            "invalid UTF-8": b'{"q":"\xff"}',
            "unpaired surrogate": br'{"q":"\ud800"}',
            "missing q": b"{}",
            "extra field": b'{"q":"mug","color":"teal"}',
            "duplicate q": b'{"q":"mug","q":"teal"}',
            "array": b'["mug"]',
            "top-level string": b'"mug"',
            "number": b'{"q":17}',
            "null": b'{"q":null}',
            "boolean": b'{"q":true}',
            "object": b'{"q":{"name":"mug"}}',
            "nonstandard constant": b'{"q":NaN}',
        }
        for scenario, body in cases.items():
            with self.subTest(scenario=scenario):
                with self.assertRaises(ApiRejection) as rejection:
                    decode_query(body, max_chars=256)
                self.assertEqual(rejection.exception.status_code, 400)


class FilterQueryTests(unittest.TestCase):
    def test_mixed_query_preserves_letters_ascii_digits_and_spaces(self) -> None:
        self.assertEqual(
            filter_query("  Élan---קו\u200fמקוּם\t界9٤²\u00a0  "),
            "  Élanקומקום界9  ",
        )

    def test_combining_mark_is_discarded_without_normalization(self) -> None:
        self.assertEqual(filter_query("e\u0301 É"), "e É")

    def test_no_supported_characters_returns_empty(self) -> None:
        self.assertEqual(filter_query("?!\t🤖٤"), "")

    def test_only_supported_spaces_are_preserved(self) -> None:
        self.assertEqual(filter_query(" ?\n \u00a0! "), "   ")
