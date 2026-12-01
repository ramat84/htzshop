import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event, Lock
from typing import Any, Final, Protocol

import boto3.session
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    HTTPClientError,
    NoCredentialsError,
    ReadTimeoutError,
)
from botocore.exceptions import ConnectionError as BotoConnectionError
from botocore.parsers import ResponseParserError

from llm_api.errors import Reason, ServiceError
from llm_api.limits import Capacity, CircuitBreaker, CircuitOpen
from llm_api.messages import JsonValue
from llm_api.settings import Settings

CONNECT_TIMEOUT_SECONDS: Final[int] = 2
TIMEOUT_MARGIN_SECONDS: Final[int] = 1
THROTTLED_STATUS: Final[int] = 429
FIRST_SERVER_ERROR_STATUS: Final[int] = 500
THROTTLING_CODES: Final[frozenset[str]] = frozenset(
    {"ThrottlingException", "TooManyRequestsException"}
)
UNPARSABLE_ANSWER_ERRORS: Final[tuple[type[Exception], ...]] = (
    AttributeError,
    KeyError,
    RecursionError,
    TypeError,
    ValueError,
)

type ContentBlock = dict[str, JsonValue]
type Message = dict[str, JsonValue]
type ToolSpec = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class LlmAnswer:
    stop_reason: str
    content: list[ContentBlock]


class Llm(Protocol):
    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer: ...

    def has_free_worker(self) -> bool: ...

    def close(self) -> None: ...


class BedrockClient(Protocol):
    def converse(self, **request: Any) -> dict[str, Any]: ...


class BedrockLlm:
    def __init__(
        self,
        settings: Settings,
        breaker: CircuitBreaker,
        client_factory: Callable[[], BedrockClient] | None = None,
    ) -> None:
        self._settings: Settings = settings
        self._breaker: CircuitBreaker = breaker
        self._client_factory: Callable[[], BedrockClient] = (
            client_factory or self._create_client
        )
        self._client: BedrockClient | None = None
        self._client_lock: Lock = Lock()
        self._workers: Capacity = Capacity(settings.llm_workers)
        self._executor: ThreadPoolExecutor = ThreadPoolExecutor(settings.llm_workers)
        self._timeout_seconds: int = (
            CONNECT_TIMEOUT_SECONDS
            + settings.llm_read_timeout_seconds
            + TIMEOUT_MARGIN_SECONDS
        )

    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        request: dict[str, object] = {
            "modelId": self._settings.bedrock_model_id,
            "system": [{"text": system}],
            "messages": messages,
            "inferenceConfig": {"maxTokens": self._settings.max_output_tokens},
            "toolConfig": {"tools": tools, "toolChoice": {"any": {}}},
        }
        try:
            with self._breaker.guard(self._timeout_seconds):
                return _answer(await self._call(request))
        except CircuitOpen:
            raise ServiceError(Reason.LLM_BREAKER) from None

    def has_free_worker(self) -> bool:
        return self._workers.used < self._settings.llm_workers

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def _call(self, request: dict[str, object]) -> dict[str, Any]:
        abandoned: Event = Event()
        future: Future[dict[str, Any]] = self._submit(request, abandoned)
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await asyncio.wrap_future(future)
        except (TimeoutError, ReadTimeoutError, ConnectTimeoutError) as error:
            raise ServiceError(Reason.LLM_TIMEOUT, counts_for_breaker=True) from error
        except ClientError as error:
            raise _unavailable(retryable=_is_temporary(error)) from error
        except (BotoConnectionError, HTTPClientError) as error:
            raise _unavailable(retryable=True) from error
        except BotoCoreError as error:
            raise _unavailable(retryable=False) from error
        except ResponseParserError as error:
            raise ServiceError(Reason.LLM_UNUSABLE, retryable=True) from error
        finally:
            abandoned.set()

    def _submit(
        self, request: dict[str, object], abandoned: Event
    ) -> Future[dict[str, Any]]:
        if not self._workers.try_acquire():
            raise ServiceError(Reason.WORKERS)
        try:
            future: Future[dict[str, Any]] = self._executor.submit(
                self._run, request, abandoned
            )
        except BaseException:
            self._workers.release()
            raise
        future.add_done_callback(lambda _: self._workers.release())
        return future

    def _run(self, request: dict[str, object], abandoned: Event) -> dict[str, Any]:
        with self._client_lock:
            if self._client is None and not abandoned.is_set():
                self._client = self._client_factory()
            client: BedrockClient | None = self._client
        if client is None or abandoned.is_set():
            return {}
        try:
            return client.converse(**request)
        except UNPARSABLE_ANSWER_ERRORS as error:
            raise ResponseParserError from error

    def _create_client(self) -> BedrockClient:
        session: boto3.session.Session = boto3.session.Session()
        credentials: Credentials | None = session.get_credentials()
        if credentials is None:
            raise NoCredentialsError
        return session.client(
            "bedrock-runtime",
            region_name=self._settings.aws_region,
            endpoint_url=self._settings.aws_endpoint_url_bedrock_runtime,
            config=Config(
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                read_timeout=self._settings.llm_read_timeout_seconds,
                retries={"total_max_attempts": 1, "mode": "standard"},
                max_pool_connections=self._settings.llm_workers,
                ignore_configured_endpoint_urls=True,
            ),
        )


def _answer(response: dict[str, Any]) -> LlmAnswer:
    match response:
        case {
            "stopReason": str(stop_reason),
            "output": {"message": {"content": list(content)}},
        } if all(isinstance(block, dict) for block in content):
            return LlmAnswer(stop_reason, content)
        case _:
            raise ServiceError(Reason.LLM_UNUSABLE, retryable=True)


def _unavailable(*, retryable: bool) -> ServiceError:
    return ServiceError(
        Reason.LLM_UNAVAILABLE, retryable=retryable, counts_for_breaker=True
    )


def _is_temporary(error: ClientError) -> bool:
    status: int = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    code: str = error.response.get("Error", {}).get("Code", "")
    return (
        status == THROTTLED_STATUS
        or status >= FIRST_SERVER_ERROR_STATUS
        or code in THROTTLING_CODES
    )
