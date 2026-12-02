from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import zip_longest
from time import monotonic
from typing import Final

from llm_api.actions import (
    SYSTEM_PROMPT,
    Action,
    Reject,
    Search,
    Select,
    Tool,
    first_message,
    parse_action,
    search_exchange,
    tool_specs,
)
from llm_api.candidates import Candidates
from llm_api.errors import Reason, ServiceError
from llm_api.llm import Llm, LlmAnswer, Message
from llm_api.messages import Outcome
from llm_api.request_log import RequestStats
from llm_api.settings import Settings
from llm_api.web_api import Product, WebApi

MIN_CALLS_TO_START: Final[int] = 2
SEARCH_WINDOW_SECONDS: Final[float] = 10.0
RETRY_PROMPT: Final[str] = (
    SYSTEM_PROMPT + "\n\nAn earlier attempt found no suitable products. "
    "Choose a different retrieval approach for this attempt."
)


@dataclass(frozen=True, slots=True)
class AgentResult:
    outcome: Outcome
    products: list[Product]
    message: str = ""


class SearchAgent:
    def __init__(self, llm: Llm, web_api: WebApi, settings: Settings) -> None:
        self._llm: Llm = llm
        self._web_api: WebApi = web_api
        self._settings: Settings = settings

    async def search(
        self,
        query: str,
        stats: RequestStats,
        extend_deadline: Callable[[], None],
        initial: Sequence[Product] = (),
    ) -> AgentResult:
        run = _Run(
            self._llm, self._web_api, self._settings, query, stats, SYSTEM_PROMPT, initial
        )
        result = await run.result()
        if result.outcome is not Outcome.NO_RESULTS:
            return result
        extend_deadline()
        retry = _Run(
            self._llm, self._web_api, self._settings, query, stats, RETRY_PROMPT, initial
        )
        retried = await retry.result()
        return retried if retried.outcome is Outcome.FOUND else result


class _Run:
    def __init__(
        self,
        llm: Llm,
        web_api: WebApi,
        settings: Settings,
        query: str,
        stats: RequestStats,
        prompt: str,
        initial: Sequence[Product],
    ) -> None:
        self._llm: Llm = llm
        self._web_api: WebApi = web_api
        self._settings: Settings = settings
        self._stats: RequestStats = stats
        self._prompt: str = prompt
        self._candidates: Candidates = Candidates(
            query, settings.max_candidates_per_step, settings.max_results
        )
        self._messages: list[Message] = [
            first_message(query, self._candidates.add(initial))
        ]
        self._calls_left: int = settings.max_llm_calls
        self._searches_left: int = settings.max_searches
        self._searched_queries: set[tuple[str, ...]] = set()
        self._has_searched: bool = False
        self._retry_left: bool = True
        self._search_deadline: float | None = None

    async def result(self) -> AgentResult:
        while True:
            match await self._next_action():
                case Reject():
                    return AgentResult(Outcome.IRRELEVANT, [])
                case Select(product_ids, message):
                    return self._selection(product_ids, message)
                case Search() as action:
                    if self._has_searched and self._search_window_ended():
                        continue
                    await self._search(action)

    async def _next_action(self) -> Action:
        while True:
            if not self._has_searched and self._calls_left < MIN_CALLS_TO_START:
                raise ServiceError(Reason.LLM_UNUSABLE)
            try:
                return await self._ask()
            except ServiceError as error:
                if self._calls_left == 0 or not self._may_retry(error):
                    raise

    async def _ask(self) -> Action:
        offered: frozenset[Tool] = self._offered_tools()
        self._calls_left -= 1
        self._stats.llm_calls += 1
        answer: LlmAnswer = await self._llm.converse(
            self._prompt, list(self._messages), tool_specs(offered, self._settings)
        )
        if self._search_deadline is None:
            self._search_deadline = monotonic() + SEARCH_WINDOW_SECONDS
        return parse_action(answer, offered, self._settings)

    def _offered_tools(self) -> frozenset[Tool]:
        if not self._has_searched:
            return frozenset({Tool.SEARCH, Tool.REJECT})
        if (
            self._calls_left == 1
            or self._searches_left == 0
            or self._search_window_ended()
        ):
            return frozenset({Tool.SELECT})
        return frozenset({Tool.SEARCH, Tool.SELECT})

    def _search_window_ended(self) -> bool:
        return self._search_deadline is not None and monotonic() >= self._search_deadline

    def _may_retry(self, error: ServiceError) -> bool:
        may_retry: bool = error.retryable and self._retry_left
        if may_retry:
            self._retry_left = False
        return may_retry

    def _selection(self, product_ids: tuple[str, ...], message: str) -> AgentResult:
        products: list[Product] = self._candidates.choose(
            product_ids, self._settings.max_results
        )
        outcome: Outcome = Outcome.FOUND if products else Outcome.NO_RESULTS
        if bool(product_ids) != bool(products):
            message = ""
        return AgentResult(outcome, products, message)

    async def _search(self, action: Search) -> None:
        self._has_searched = True
        found = await self._search_terms(action.terms)
        self._messages += search_exchange(
            action, self._candidates.add(found), self._searches_left
        )

    async def _search_terms(self, terms: tuple[str, ...]) -> list[Product]:
        pages: list[list[Product]] = []
        reserve: int = int(self._calls_left > 1 and self._searches_left > 1)
        unsearched: list[str] = [
            term for term in terms if (term.casefold(),) not in self._searched_queries
        ]
        for index, term in enumerate(unsearched[: self._searches_left - reserve]):
            if index and self._search_window_ended():
                break
            pages.append(await self._lookup((term,)))
        return [
            product
            for rank in zip_longest(*pages)
            for product in rank
            if product is not None
        ]

    async def _lookup(self, terms: tuple[str, ...]) -> list[Product]:
        self._searches_left -= 1
        self._searched_queries.add(tuple(term.casefold() for term in terms))
        try:
            return await self._call_web_api(terms)
        except ServiceError as error:
            if not self._may_retry(error):
                raise
        return await self._call_web_api(terms)

    async def _call_web_api(self, terms: tuple[str, ...]) -> list[Product]:
        self._stats.searches += 1
        return await self._web_api.search(terms)
