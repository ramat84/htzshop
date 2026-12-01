from typing import Protocol

from .contracts import Product


class ProductRepository(Protocol):
    async def sample(self, *, limit: int) -> tuple[Product, ...]: ...

    async def search(
        self, query: str, *, limit: int
    ) -> tuple[Product, ...]: ...
