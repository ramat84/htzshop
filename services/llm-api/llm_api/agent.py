from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class AgentResult:
    outcome: Outcome
    products: list[Product]


class SearchAgent:
    def __init__(self, llm: Llm, web_api: WebApi, settings: Settings) -> None:
        self._llm: Llm = llm
        self._web_api: WebApi = web_api
        self._settings: Settings = settings

    async def search(self, query: str, stats: RequestStats) -> AgentResult:
        return await _Run(self._llm, self._web_api, self._settings, query, stats).result()


class _Run:
    def __init__(
        self,
        llm: Llm,
        web_api: WebApi,
        settings: Settings,
        query: str,
        stats: RequestStats,
    ) -> None:
        self._llm: Llm = llm
        self._web_api: WebApi = web_api
        self._settings: Settings = settings
        self._stats: RequestStats = stats
        self._messages: list[Message] = [first_message(query)]
        self._candidates: Candidates = Candidates(
            query, settings.max_candidates_per_step, settings.max_results
        )
        self._calls_left: int = settings.max_llm_calls
        self._searches_left: int = settings.max_searches
        self._searched_queries: set[tuple[str, ...]] = set()
        self._has_searched: bool = False
        self._retry_left: bool = True

    async def result(self) -> AgentResult:
        while True:
            match await self._next_action():
                case Reject():
                    return AgentResult(Outcome.IRRELEVANT, [])
                case Select(product_ids):
                    return self._selection(product_ids)
                case Search() as action:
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
            SYSTEM_PROMPT, list(self._messages), tool_specs(offered, self._settings)
        )
        return parse_action(answer, offered, self._settings)

    def _offered_tools(self) -> frozenset[Tool]:
        if not self._has_searched:
            return frozenset({Tool.SEARCH, Tool.REJECT})
        if self._calls_left == 1 or self._searches_left == 0:
            return frozenset({Tool.SELECT})
        return frozenset({Tool.SEARCH, Tool.SELECT})

    def _may_retry(self, error: ServiceError) -> bool:
        may_retry: bool = error.retryable and self._retry_left
        if may_retry:
            self._retry_left = False
        return may_retry

    def _selection(self, product_ids: tuple[str, ...]) -> AgentResult:
        products: list[Product] = self._candidates.choose(
            product_ids, self._settings.max_results
        )
        outcome: Outcome = Outcome.FOUND if products else Outcome.NO_RESULTS
        return AgentResult(outcome, products)

    async def _search(self, action: Search) -> None:
        self._has_searched = True
        found: list[Product] = []
        if tuple(term.casefold() for term in action.terms) not in self._searched_queries:
            found = await self._search_terms(action.terms)
        self._messages += search_exchange(
            action, self._candidates.add(found), self._searches_left
        )

    async def _search_terms(self, terms: tuple[str, ...]) -> list[Product]:
        found: list[Product] = await self._lookup(terms)
        if found or len(terms) == 1:
            return found
        reserve: int = int(self._calls_left > 1)
        unsearched: list[str] = [
            term for term in terms if (term.casefold(),) not in self._searched_queries
        ]
        for term in unsearched[:max(0, self._searches_left - reserve)]:
            found.extend(await self._lookup((term,)))
        return found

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
