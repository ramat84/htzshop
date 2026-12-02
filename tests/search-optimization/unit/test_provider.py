import json
import unittest

from optimize import GenerationError, _parse_enrichment
from optimize_db import Enrichment


def envelope(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


class ProviderResponseTests(unittest.TestCase):
    def test_final_answer_after_reasoning_and_inside_json_fence(self) -> None:
        proposed = json.dumps({
            "keywords": "toaster מצנם",
            "english_description": "A toaster.",
        })
        for content in (
            f"```json\n{proposed}\n```",
            f"<think>Internal reasoning\nnot part of the answer.</think>\n{proposed}",
            f"<think>Internal reasoning.</think>\n```JSON\n{proposed}\n```",
        ):
            with self.subTest(content=content):
                self.assertEqual(
                    _parse_enrichment(envelope(content)),
                    Enrichment("toaster מצנם", "A toaster."),
                )

    def test_truncation_reports_token_limit_without_echoing_content(self) -> None:
        response = json.dumps({"choices": [{
            "finish_reason": "length",
            "message": {"content": "<think>private model output"},
        }]}).encode()
        with self.assertRaisesRegex(GenerationError, "^Provider response was truncated at the token limit\\.$"):
            _parse_enrichment(response)

    def test_missing_final_answer_is_reported(self) -> None:
        response = b'{"choices":[{"message":{"content":null}}]}'
        with self.assertRaisesRegex(GenerationError, "no final answer text"):
            _parse_enrichment(response)

    def test_valid_enrichment_normalizes_whitespace(self) -> None:
        proposed = json.dumps({
            "keywords": "  toaster\tמצנם ",
            "english_description": " A toaster\n with two slots. ",
        })
        self.assertEqual(
            _parse_enrichment(envelope(proposed)),
            Enrichment("toaster מצנם", "A toaster with two slots."),
        )

    def test_invalid_enrichment_is_rejected(self) -> None:
        cases = {
            "missing Hebrew": '{"keywords":"toaster","english_description":"A toaster"}',
            "missing English": '{"keywords":"מצנם","english_description":"A toaster"}',
            "duplicate field": '{"keywords":"מצנם toaster","keywords":"מצנם toaster","english_description":"A toaster"}',
            "unknown field": '{"keywords":"מצנם toaster","english_description":"A toaster","price":1}',
            "English description with Hebrew": '{"keywords":"מצנם toaster","english_description":"מצנם toaster"}',
        }
        for condition, proposed in cases.items():
            with self.subTest(condition=condition), self.assertRaises(GenerationError):
                _parse_enrichment(envelope(proposed))

    def test_exact_length_limits_are_accepted(self) -> None:
        proposed = json.dumps({
            "keywords": "מ" + "a" * 511, "english_description": "b" * 1024,
        })
        result = _parse_enrichment(envelope(proposed))
        self.assertEqual(len(result.keywords), 512)
        self.assertEqual(len(result.english_description), 1024)

    def test_overlong_fields_are_rejected(self) -> None:
        cases = [("מ" + "a" * 512, "b"), ("מa", "b" * 1025)]
        for keywords, description in cases:
            with self.subTest(size=(len(keywords), len(description))), self.assertRaises(GenerationError):
                _parse_enrichment(envelope(json.dumps({
                    "keywords": keywords, "english_description": description,
                })))
