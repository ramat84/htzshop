from collections.abc import Sequence
from typing import Final

from llm_api.text import clean_catalog_text, name_key
from llm_api.web_api import Product, product_key

MAX_EXACT_NAMES: Final[int] = 50
FIELD_LIMITS: Final[dict[str, int]] = {
    "name": 120,
    "brand": 60,
    "category": 60,
    "subcategory": 60,
    "description": 200,
    "attributes": 160,
}

type Candidate = dict[str, str]


class Candidates:
    def __init__(
        self, query: str, per_step: int, max_exact: int = MAX_EXACT_NAMES
    ) -> None:
        self._query_key: str = name_key(query)
        self._per_step: int = per_step
        self._max_exact: int = max_exact
        self._shown: dict[str, Product] = {}
        self._exact: dict[str, Product] = {}

    def add(self, found: Sequence[Product]) -> list[Candidate]:
        new: dict[str, Product] = {}
        for product in found:
            key: str | None = product_key(product)
            if key is not None and key not in self._shown and key not in new:
                new[key] = self._exact.get(key, product)
        exact: list[str] = [key for key, product in new.items() if self._is_exact(product)]
        shown: list[str] = list(dict.fromkeys([*exact, *new]))[: self._per_step]
        self._shown.update((key, new[key]) for key in shown)
        self._keep_exact(new, exact)
        return [_candidate(key, new[key]) for key in shown]

    def choose(self, product_ids: Sequence[str], limit: int) -> list[Product]:
        known: dict[str, Product] = self._shown | self._exact
        selected: list[str] = [key for key in product_ids if key in known]
        ordered: list[str] = [
            *(key for key in selected if key in self._exact),
            *self._exact,
            *selected,
        ]
        return [known[key] for key in dict.fromkeys(ordered)][:limit]

    def _is_exact(self, product: Product) -> bool:
        match product.get("name"):
            case str(name):
                return name_key(name) == self._query_key
            case _:
                return False

    def _keep_exact(self, new: dict[str, Product], exact: list[str]) -> None:
        unshown: int = sum(key not in self._shown for key in self._exact)
        for key in exact:
            if key in self._shown or key in self._exact:
                self._exact[key] = new[key]
            elif unshown < self._max_exact:
                self._exact[key] = new[key]
                unshown += 1


def _candidate(key: str, product: Product) -> Candidate:
    candidate: Candidate = {"id": key}
    for field, limit in FIELD_LIMITS.items():
        match product.get(field):
            case str(value):
                candidate[field] = clean_catalog_text(value, limit)
    return candidate
