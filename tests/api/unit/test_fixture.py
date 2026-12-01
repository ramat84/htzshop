import unittest

from product_api.contracts import Product
from product_api.fixture import FixtureProductRepository, SYNTHETIC_PRODUCTS


IMAGE_URL = "https://example.com/mug.jpg"


class FixtureLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_sample_returns_unique_products_within_requested_cap(self) -> None:
        products: tuple[Product, ...] = tuple(
            Product(index, f"Sample {index}", 20, IMAGE_URL) for index in range(6)
        )
        repository: FixtureProductRepository = FixtureProductRepository(products)

        sample: tuple[Product, ...] = await repository.sample(limit=4)

        self.assertIsInstance(sample, tuple)
        self.assertEqual(len(sample), 4)
        self.assertEqual(len(set(sample)), 4)
        self.assertTrue(set(sample).issubset(products))

    async def test_sample_returns_all_products_when_fewer_than_limit(self) -> None:
        product: Product = Product(1, "Sample", 20, IMAGE_URL)
        repository: FixtureProductRepository = FixtureProductRepository((product,))

        self.assertEqual(await repository.sample(limit=4), (product,))

    async def test_sample_of_empty_fixture_returns_empty_tuple(self) -> None:
        repository: FixtureProductRepository = FixtureProductRepository(())

        self.assertEqual(await repository.sample(limit=4), ())

    async def test_search_matches_all_substrings_with_unicode_casefold(self) -> None:
        repository: FixtureProductRepository = FixtureProductRepository(
            (
                Product(3, "Straße Blue Cup", 20, IMAGE_URL),
                Product(2, "Blue Jar", 20, IMAGE_URL),
                Product(1, "Straße Red Cup", 20, IMAGE_URL),
            )
        )

        self.assertEqual(
            await repository.search("  STRASSE  lu ", limit=10),
            (Product(3, "Straße Blue Cup", 20, IMAGE_URL),),
        )

    async def test_search_orders_matches_by_id_and_stops_at_limit(self) -> None:
        repository: FixtureProductRepository = FixtureProductRepository(
            (Product(3, "Mug", 20, IMAGE_URL), Product(2, "Mug", 20, IMAGE_URL), Product(1, "Mug", 20, IMAGE_URL))
        )

        self.assertEqual(
            await repository.search("mug", limit=2),
            (Product(1, "Mug", 20, IMAGE_URL), Product(2, "Mug", 20, IMAGE_URL)),
        )

    async def test_default_fixture_returns_documented_multilingual_matches(self) -> None:
        repository: FixtureProductRepository = FixtureProductRepository()

        self.assertEqual(
            await repository.search("קומקום kettle", limit=10),
            (
                SYNTHETIC_PRODUCTS[0],
                SYNTHETIC_PRODUCTS[1],
            ),
        )

    async def test_search_without_matches_returns_empty_tuple(self) -> None:
        repository: FixtureProductRepository = FixtureProductRepository()

        self.assertEqual(await repository.search("paper lantern", limit=10), ())


class FixtureValidationTests(unittest.TestCase):
    def test_fixture_accepts_boundary_lengths(self) -> None:
        products: tuple[Product, ...] = (
            Product(1, "界", 20, IMAGE_URL),
            Product(2, "界" * 200, 0, "x" * 2048),
        )

        self.assertIsInstance(
            FixtureProductRepository(products), FixtureProductRepository
        )

    def test_fixture_rejects_invalid_product_fields(self) -> None:
        cases: dict[str, Product] = {
            "string id": Product("1", "Mug", 20, IMAGE_URL),
            "boolean id": Product(True, "Mug", 20, IMAGE_URL),
            "string price": Product(1, "Mug", "20", IMAGE_URL),
            "boolean price": Product(1, "Mug", True, IMAGE_URL),
            "numeric image URL": Product(1, "Mug", 20, 123),
            "blank image URL": Product(1, "Mug", 20, " "),
            "oversized image URL": Product(1, "Mug", 20, "x" * 2049),
            "empty name": Product(1, "", 20, IMAGE_URL),
            "blank name": Product(1, " \t", 20, IMAGE_URL),
            "name over 200 code points": Product(1, "界" * 201, 20, IMAGE_URL),
            "name outside valid Unicode": Product(1, "\ud800", 20, IMAGE_URL),
        }
        for scenario, product in cases.items():
            with self.subTest(scenario=scenario):
                with self.assertRaises(ValueError):
                    FixtureProductRepository((product,))

    def test_fixture_rejects_duplicate_ids_with_different_names(self) -> None:
        with self.assertRaises(ValueError):
            FixtureProductRepository(
                (Product(1, "Blue Cup", 20, IMAGE_URL), Product(1, "Red Cup", 20, IMAGE_URL))
            )
