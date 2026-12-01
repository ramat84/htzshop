import random

from product_api.contracts import Product, validate_products


SYNTHETIC_PRODUCTS: tuple[Product, ...] = (
    Product(
        1, "קומקום Kettle Teal 2", 129,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle",
    ),
    Product(
        2, "קומקום Kettle Coral 3", 139,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=Electric%20Kettle",
    ),
    Product(
        3, "Aurora Vacuum 4", 249,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=cordless%20vacuum",
    ),
    Product(
        4, "מנורת Atlas", 89,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=desk%20lamp",
    ),
    Product(
        5, "Élan Travel Mug", 59,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=Travel%20Mug",
    ),
    Product(
        6, "Orbit Mixing Bowl", 49,
        "https://placehold.co/600x600/f4f4f5/27272a/png?text=Salad%20Bowl",
    ),
)


class FixtureProductRepository:
    def __init__(
        self, products: tuple[Product, ...] = SYNTHETIC_PRODUCTS
    ) -> None:
        validate_products(products)
        self._products: tuple[Product, ...] = products
        self._search_rows: tuple[tuple[Product, str], ...] = tuple(
            (product, product.name.casefold())
            for product in sorted(products, key=lambda product: product.id)
        )

    async def sample(self, *, limit: int) -> tuple[Product, ...]:
        count: int = min(limit, len(self._products))
        return tuple(random.sample(self._products, count))

    async def search(self, query: str, *, limit: int) -> tuple[Product, ...]:
        terms: tuple[str, ...] = tuple(
            term.casefold() for term in query.split(" ") if term
        )
        matches: list[Product] = []
        product: Product
        name: str
        for product, name in self._search_rows:
            if all(term in name for term in terms):
                matches.append(product)
                if len(matches) == limit:
                    break
        return tuple(matches)
