import unittest
from dataclasses import FrozenInstanceError, asdict, replace
from typing import cast

from product_api.contracts import ApiLimits, Product


class ApiLimitsTests(unittest.TestCase):
    def test_defaults_match_documented_bounds_rates_and_deadlines(self) -> None:
        self.assertEqual(
            asdict(ApiLimits()),
            {
                "max_body_bytes": 4096,
                "max_query_chars": 256,
                "random_limit": 4,
                "search_limit": 10,
                "max_in_flight": 8,
                "rate_capacity": 20,
                "rate_per_second": 10.0,
                "body_timeout_seconds": 2.0,
                "repository_timeout_seconds": 0.5,
            },
        )

    def test_positive_injected_caps_and_timing_values_are_accepted(self) -> None:
        limits: ApiLimits = ApiLimits(
            random_limit=1, search_limit=1, body_timeout_seconds=0.25
        )

        self.assertEqual(
            (limits.random_limit, limits.search_limit, limits.body_timeout_seconds),
            (1, 1, 0.25),
        )

    def test_result_caps_above_documented_maxima_are_rejected(self) -> None:
        for field, value in (("random_limit", 5), ("search_limit", 11)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    replace(ApiLimits(), **{field: value})

    def test_integer_bounds_reject_invalid_values(self) -> None:
        for field in (
            "max_body_bytes",
            "max_query_chars",
            "random_limit",
            "search_limit",
            "max_in_flight",
            "rate_capacity",
        ):
            for value in (0, -1, 1.5, True, "4"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValueError):
                        replace(ApiLimits(), **{field: cast(int, value)})

    def test_rates_and_deadlines_reject_nonpositive_or_nonfinite_values(self) -> None:
        for field in (
            "rate_per_second",
            "body_timeout_seconds",
            "repository_timeout_seconds",
        ):
            for value in (0, -1, float("inf"), float("nan"), True, "2"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValueError):
                        replace(ApiLimits(), **{field: cast(float, value)})

    def test_limits_are_immutable(self) -> None:
        limits: ApiLimits = ApiLimits()

        with self.assertRaises(FrozenInstanceError):
            setattr(limits, "max_in_flight", 1)


class ProductTests(unittest.TestCase):
    def test_product_is_immutable(self) -> None:
        product: Product = Product(1, "Mug", 20, "https://example.com/mug.jpg")

        with self.assertRaises(FrozenInstanceError):
            setattr(product, "name", "Cup")
