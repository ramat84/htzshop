import time
import os

import httpx2
from starlette.types import ASGIApp

from llm_api.app import create_app
from llm_api.limits import CircuitBreaker
from llm_api.llm import ANTHROPIC_URL, ClaudeLlm
from llm_api.request_log import configure_logging
from llm_api.settings import Settings, load_settings


class LocalClaudeTransport(httpx2.AsyncHTTPTransport):
    def __init__(self, target: str) -> None:
        super().__init__(trust_env=False, retries=0)
        self._target: str = target

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == ANTHROPIC_URL
        request.url = httpx2.URL(self._target + "/v1/messages")
        return await super().handle_async_request(request)


def create() -> ASGIApp:
    settings: Settings = load_settings(os.environ)
    configure_logging()
    provider: ClaudeLlm = ClaudeLlm(
        settings,
        CircuitBreaker(settings.breaker_failures, settings.breaker_seconds, time.monotonic),
        LocalClaudeTransport(os.environ["TEST_LLM_URL"]),
    )
    return create_app(settings, llm=provider)
