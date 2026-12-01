from __future__ import annotations

import json
import sys
import unicodedata
import unittest

import support

from llm_api.messages import AnswerTooLarge, Outcome, envelope
from llm_api.text import clean_catalog_text, filter_text, name_key

VECTORS: dict[str, str] = {
    "iPhone-16": "iPhone 16",
    "שָׁלוֹם": unicodedata.normalize("NFC", "שָׁלוֹם"),
    "צ׳יפס": "ציפס",
    "צ'יפס": "ציפס",
    "צה״ל": "צהל",
    'צה"ל': "צהל",
    "צה''ל": "צהל",
    "dog's": "dogs",
    "don’t": "dont",
    "a'''b": "a b",
    'a""b': "a b",
    "a'\"b": "a b",
    "'ab'": "ab",
    "a' b": "a b",
    "5'a": "5 a",
    '27"x': "27 x",
    "a«b": "a b",
    "a‏'b": "a b",
    "a`b": "ab",
    "oʼb": "oʼb",
    "é'a": "éa",
    "c'́a": "c a",
    "צָ׳י": "צָי",
    "ᄀ'ᅡ": "가",
    "हिन्दी": "हिन्दी",
    "é": "é",
    "x\U0001f600️y": "x y",
    "1⃣": "1",
    "١①Ⅷ１": "",
    "‮a​b c\td": "a b c d",
    "́ㅤ": "",
    "ab͏c": "ab c",
    "?!": "",
    "": "",
    "  a   b  ": "a b",
}


class FilterTextTests(unittest.TestCase):
    def test_design_vectors_give_documented_output(self) -> None:
        for source, expected in VECTORS.items():
            with self.subTest(source=ascii(source)):
                self.assertEqual(filter_text(source), expected)

    def test_every_code_point_in_context_gives_only_allowed_stable_nfc_text(self) -> None:
        for number in range(sys.maxunicode + 1):
            if 0xD800 <= number <= 0xDFFF:
                continue
            for source in (chr(number), f"a{chr(number)}'ב"):
                result: str = filter_text(source)
                self.assertTrue(all(_allowed(item) for item in result), ascii(source))
                self.assertTrue(unicodedata.is_normalized("NFC", result), ascii(source))
                self.assertEqual(filter_text(result), result, ascii(source))

    def test_name_key_ignores_case_and_joiners(self) -> None:
        self.assertEqual(name_key("IPHONE-16 Dog's"), name_key("iphone 16 dogs"))

    def test_clean_catalog_text_removes_controls_and_cuts(self) -> None:
        self.assertEqual(clean_catalog_text(" a‮\n b  c ", 4), "a b ")


class EnvelopeTests(unittest.TestCase):
    def test_every_outcome_has_exactly_three_fields_and_no_results(self) -> None:
        expected: dict[str, int] = {
            "FOUND": 200, "IRRELEVANT": 400, "NO_RESULTS": 404, "UNKNOWN_PATH": 404,
            "METHOD_NOT_ALLOWED": 405, "BODY_TIMEOUT": 408, "BODY_TOO_LARGE": 413,
            "UNSUPPORTED_MEDIA_TYPE": 415, "INVALID_REQUEST": 422, "RATE_LIMITED": 429,
            "SERVER_ERROR": 500, "OVERLOADED": 503,
        }
        self.assertEqual({item.name: item.status for item in Outcome}, expected)
        for outcome in Outcome:
            value: object = json.loads(envelope(outcome))
            self.assertEqual(
                value, {"status_code": outcome.status, "status_text": outcome.text, "results": []}
            )

    def test_irrelevant_text_has_fixed_hebrew_advice_and_three_examples(self) -> None:
        text: str = json.loads(envelope(Outcome.IRRELEVANT))["status_text"]
        self.assertTrue(text.startswith("החיפוש לא מתאים: "))
        self.assertGreaterEqual(text.count('"') // 2, 3)
        self.assertEqual(envelope(Outcome.IRRELEVANT), envelope(Outcome.IRRELEVANT, [{"id": "x"}]))

    def test_answer_of_exactly_the_limit_is_whole_and_one_more_byte_drops_last(self) -> None:
        for text in ("a", "א"):
            base: int = len(envelope(Outcome.FOUND, [{"id": "1"}, {"id": "2", "name": ""}]))
            room: int = 262144 - base
            width: int = len(text.encode())
            name: str = text * (room // width) + "b" * (room % width)
            whole: bytes = envelope(Outcome.FOUND, [{"id": "1"}, {"id": "2", "name": name}])
            self.assertEqual(len(whole), 262144)
            cut: bytes = envelope(
                Outcome.FOUND, [{"id": "1"}, {"id": "2", "name": name + "b"}, {"id": "3"}]
            )
            self.assertEqual(json.loads(cut)["results"], [{"id": "1"}])

    def test_product_after_the_first_that_does_not_fit_is_left_out(self) -> None:
        products: list[dict[str, str]] = [{"id": "1"}, {"id": "2", "name": "x" * 262144}, {"id": "3"}]
        self.assertEqual(json.loads(envelope(Outcome.FOUND, products))["results"], [{"id": "1"}])

    def test_first_product_too_large_raises(self) -> None:
        with self.assertRaises(AnswerTooLarge):
            envelope(Outcome.FOUND, [{"id": "1", "name": "x" * 262144}, {"id": "2"}])


def _allowed(character: str) -> bool:
    return character in "0123456789 " or unicodedata.category(character)[0] in "L" or (
        unicodedata.category(character) in ("Mn", "Mc")
    )
