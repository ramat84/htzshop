from enum import StrEnum

from llm_api.messages import Outcome


class Reason(StrEnum):
    OK = "ok"
    NO_RESULTS = "no_results"
    IRRELEVANT = "irrelevant"
    EMPTY_QUERY = "empty_query"
    HOST = "host"
    PATH = "path"
    METHOD = "method"
    MEDIA_TYPE = "media_type"
    LENGTH = "length"
    BODY_TIMEOUT = "body_timeout"
    BODY_TOO_LARGE = "body_too_large"
    INVALID_REQUEST = "invalid_request"
    CLIENT_RATE = "client_rate"
    GLOBAL_RATE = "global_rate"
    OPEN_REQUESTS = "open_requests"
    CONCURRENCY = "concurrency"
    WORKERS = "workers"
    DEADLINE = "deadline"
    DISCONNECTED = "disconnected"
    LLM_TIMEOUT = "llm_timeout"
    LLM_UNAVAILABLE = "llm_unavailable"
    LLM_REFUSED = "llm_refused"
    LLM_UNUSABLE = "llm_unusable"
    LLM_BREAKER = "llm_breaker"
    WEB_API_TIMEOUT = "web_api_timeout"
    WEB_API_UNAVAILABLE = "web_api_unavailable"
    WEB_API_STATUS = "web_api_status"
    WEB_API_INVALID = "web_api_invalid"
    WEB_API_BREAKER = "web_api_breaker"
    INTERNAL = "internal"


class ApiError(Exception):
    def __init__(
        self,
        outcome: Outcome,
        reason: Reason,
        *,
        retry_after: int | None = None,
        allow: str | None = None,
    ) -> None:
        super().__init__(reason.value)
        self.outcome: Outcome = outcome
        self.reason: Reason = reason
        self.retry_after: int | None = retry_after
        self.allow: str | None = allow


class ServiceError(ApiError):
    def __init__(
        self,
        reason: Reason,
        *,
        retryable: bool = False,
        counts_for_breaker: bool = False,
    ) -> None:
        super().__init__(Outcome.SERVER_ERROR, reason)
        self.retryable: bool = retryable
        self.counts_for_breaker: bool = counts_for_breaker


class ClientDisconnected(Exception):
    pass
