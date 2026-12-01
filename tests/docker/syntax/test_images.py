from __future__ import annotations

import unittest

from syntax import helpers


class ImageSyntaxTests(unittest.TestCase):
    def test_api_healthchecks_call_actual_http_services(self) -> None:
        instructions = {
            instruction.stage: instruction.arguments
            for instruction in helpers.dockerfile_instructions()
            if instruction.keyword == "HEALTHCHECK"
        }
        self.assertIn("check-http 8080 website-api", instructions["website-api"])
        self.assertIn("check-http 8000 llm-api", instructions["llm-api"])
        self.assertIn("htzshop-ready", instructions["db"])
        self.assertIn("wget ", instructions["web"])
