import asyncio
import json
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Final, Never, Protocol

import httpx2

from llm_api.errors import Reason, ServiceError
from llm_api.limits import CircuitBreaker, CircuitOpen
from llm_api.messages import JsonValue
from llm_api.settings import Settings

ANTHROPIC_URL: Final[str] = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION: Final[str] = "2023-06-01"
CONNECT_TIMEOUT_SECONDS: Final[int] = 2
TIMEOUT_MARGIN_SECONDS: Final[int] = 1
MAX_ANSWER_BYTES: Final[int] = 262144
TRANSIENT_STATUSES: Final[frozenset[int]] = frozenset({408, 429, 500, 502, 503, 504, 529})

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

    def close(self) -> Awaitable[None] | None: ...


class _HttpLlm:
    def __init__(
        self,
        settings: Settings,
        breaker: CircuitBreaker,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings: Settings = settings
        self._breaker: CircuitBreaker = breaker
        self._slots: asyncio.Semaphore = asyncio.Semaphore(settings.llm_workers)
        self._timeout_seconds: int = (
            CONNECT_TIMEOUT_SECONDS
            + settings.llm_read_timeout_seconds
            + TIMEOUT_MARGIN_SECONDS
        )
        self._transport: httpx2.AsyncBaseTransport = (
            transport
            if transport is not None
            else httpx2.AsyncHTTPTransport(
                trust_env=False,
                retries=0,
                limits=httpx2.Limits(
                    max_connections=settings.llm_workers,
                    max_keepalive_connections=settings.llm_workers,
                ),
            )
        )

    def has_free_worker(self) -> bool:
        return not self._slots.locked()

    async def close(self) -> None:
        await self._transport.aclose()

    async def _post(
        self, url: str, headers: dict[str, str], payload: dict[str, JsonValue]
    ) -> JsonValue:
        if not self.has_free_worker():
            raise ServiceError(Reason.WORKERS)
        read_timeout: int = self._settings.llm_read_timeout_seconds
        request: httpx2.Request = httpx2.Request(
            "POST",
            url,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                **headers,
            },
            content=_json_text(payload).encode("utf-8"),
            extensions={
                "timeout": {
                    "connect": CONNECT_TIMEOUT_SECONDS,
                    "read": read_timeout,
                    "write": read_timeout,
                    "pool": CONNECT_TIMEOUT_SECONDS,
                }
            },
        )
        try:
            with self._breaker.guard(self._timeout_seconds):
                return await self._send(request)
        except CircuitOpen:
            raise ServiceError(Reason.LLM_BREAKER) from None

    async def _send(self, request: httpx2.Request) -> JsonValue:
        try:
            async with asyncio.timeout(self._timeout_seconds), self._slots:
                response: httpx2.Response = await self._transport.handle_async_request(
                    request
                )
                try:
                    return _parse_json(await _read_answer(response))
                finally:
                    await response.aclose()
        except (TimeoutError, httpx2.TimeoutException) as error:
            raise ServiceError(Reason.LLM_TIMEOUT, counts_for_breaker=True) from error
        except (httpx2.NetworkError, httpx2.RemoteProtocolError) as error:
            raise ServiceError(
                Reason.LLM_UNAVAILABLE, retryable=True, counts_for_breaker=True
            ) from error
        except httpx2.TransportError as error:
            raise ServiceError(Reason.LLM_UNAVAILABLE, counts_for_breaker=True) from error


class ClaudeLlm(_HttpLlm):
    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        offered: list[JsonValue] = [
            {"name": name, "description": description, "input_schema": schema}
            for name, description, schema in map(_tool_spec, tools)
        ]
        payload: dict[str, JsonValue] = {
            "model": self._settings.provider_model,
            "system": system,
            "messages": [_claude_message(message) for message in messages],
            "max_tokens": self._settings.max_output_tokens,
            "tools": offered,
            "tool_choice": {"type": "any", "disable_parallel_tool_use": True},
        }
        answer: JsonValue = await self._post(
            ANTHROPIC_URL,
            {
                "anthropic-version": ANTHROPIC_VERSION,
                "x-api-key": self._settings.provider_api_key,
            },
            payload,
        )
        match answer:
            case {"role": "assistant", "stop_reason": str(reason), "content": list(blocks)}:
                return LlmAnswer(reason, [_claude_block(block) for block in blocks])
            case _:
                raise _unusable()


class OpenAiCompatibleLlm(_HttpLlm):
    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        offered: list[JsonValue] = [
            {
                "type": "function",
                "function": {"name": name, "description": description, "parameters": schema},
            }
            for name, description, schema in map(_tool_spec, tools)
        ]
        payload: dict[str, JsonValue] = {
            "model": self._settings.provider_model,
            "messages": [
                {"role": "system", "content": system},
                *[_compatible_message(message) for message in messages],
            ],
            "max_completion_tokens": self._settings.max_output_tokens,
            "tools": offered,
            "tool_choice": "required",
            "parallel_tool_calls": False,
        }
        key: str = self._settings.provider_api_key
        headers: dict[str, str] = {"Authorization": f"Bearer {key}"} if key else {}
        answer: JsonValue = await self._post(
            self._settings.compatible_base_url + "/chat/completions", headers, payload
        )
        return _compatible_answer(answer)


def _tool_spec(value: ToolSpec) -> tuple[str, str, dict[str, JsonValue]]:
    match value:
        case {
            "toolSpec": {
                "name": str(name),
                "description": str(description),
                "inputSchema": {"json": dict(schema)},
            }
        }:
            return name, description, schema
        case _:
            raise _unusable()


def _message_parts(message: Message) -> tuple[str, list[JsonValue]]:
    match message:
        case {"role": str(role), "content": list(content)} if role in ("user", "assistant"):
            return role, content
        case _:
            raise _unusable()


def _claude_message(message: Message) -> Message:
    role, content = _message_parts(message)
    blocks: list[JsonValue] = []
    for block in content:
        match block:
            case {"text": str(text)}:
                blocks.append({"type": "text", "text": text})
            case {"toolUse": {"toolUseId": str(use_id), "name": str(name), "input": dict(args)}}:
                blocks.append({"type": "tool_use", "id": use_id, "name": name, "input": args})
            case {"toolResult": {"toolUseId": str(use_id), "content": [{"json": evidence}]}}:
                blocks.append(
                    {"type": "tool_result", "tool_use_id": use_id, "content": _json_text(evidence)}
                )
            case _:
                raise _unusable()
    return {"role": role, "content": blocks}


def _claude_block(block: JsonValue) -> ContentBlock:
    match block:
        case {"type": "text", "text": str(text)}:
            return {"text": text}
        case {"type": "tool_use", "id": str(use_id), "name": str(name), "input": dict(args)}:
            return _tool_use(use_id, name, args)
        case _:
            raise _unusable()


def _compatible_message(message: Message) -> Message:
    role, content = _message_parts(message)
    text: list[str] = []
    calls: list[JsonValue] = []
    for block in content:
        match block:
            case {"text": str(value)}:
                text.append(value)
            case {"toolUse": {"toolUseId": str(use_id), "name": str(name), "input": dict(args)}}:
                calls.append(
                    {
                        "id": use_id,
                        "type": "function",
                        "function": {"name": name, "arguments": _json_text(args)},
                    }
                )
            case {"toolResult": {"toolUseId": str(use_id), "content": [{"json": evidence}]}}:
                return {"role": "tool", "tool_call_id": use_id, "content": _json_text(evidence)}
            case _:
                raise _unusable()
    translated: Message = {"role": role, "content": "\n".join(text) or None}
    if calls:
        translated["tool_calls"] = calls
    return translated


def _compatible_answer(answer: JsonValue) -> LlmAnswer:
    match answer:
        case {"choices": [{"finish_reason": str(reason), "message": dict(message)}]} if (
            message.get("role") == "assistant"
        ):
            if reason == "content_filter" or isinstance(message.get("refusal"), str):
                return LlmAnswer("refusal", [])
            blocks: list[ContentBlock] = []
            match message.get("content"):
                case str(text):
                    blocks.append({"text": text})
                case None:
                    pass
                case _:
                    raise _unusable()
            calls: JsonValue = message.get("tool_calls", [])
            if not isinstance(calls, list):
                raise _unusable()
            blocks.extend(_compatible_call(call) for call in calls)
            stop_reason: str = {"tool_calls": "tool_use", "stop": "end_turn"}.get(
                reason, reason
            )
            return LlmAnswer(stop_reason, blocks)
        case _:
            raise _unusable()


def _compatible_call(call: JsonValue) -> ContentBlock:
    match call:
        case {
            "id": str(use_id),
            "type": "function",
            "function": {"name": str(name), "arguments": str(arguments)},
        }:
            value: JsonValue = _parse_json(arguments.encode("utf-8"))
            if isinstance(value, dict):
                return _tool_use(use_id, name, value)
    raise _unusable()


def _tool_use(use_id: str, name: str, args: dict[str, JsonValue]) -> ContentBlock:
    return {"toolUse": {"toolUseId": use_id, "name": name, "input": args}}


async def _read_answer(response: httpx2.Response) -> bytes:
    status: int = response.status_code
    if status != 200:
        transient: bool = status in TRANSIENT_STATUSES
        raise ServiceError(
            Reason.LLM_UNAVAILABLE, retryable=transient, counts_for_breaker=transient
        )
    content_types: list[str] = response.headers.get_list("Content-Type")
    encodings: list[str] = response.headers.get_list("Content-Encoding")
    if (
        len(content_types) != 1
        or content_types[0].partition(";")[0].strip().lower() != "application/json"
        or any(encoding.lower() != "identity" for encoding in encodings)
    ):
        raise _unusable()
    body: bytearray = bytearray()
    async for chunk in response.stream:
        if len(body) + len(chunk) > MAX_ANSWER_BYTES:
            raise _unusable()
        body.extend(chunk)
    return bytes(body)


def _parse_json(body: bytes) -> JsonValue:
    try:
        value: JsonValue = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_object,
            parse_constant=_reject_constant,
        )
        _json_text(value).encode("utf-8")
    except (ValueError, RecursionError):
        raise _unusable() from None
    return value


def _object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    value: dict[str, JsonValue] = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


def _reject_constant(_: str) -> Never:
    raise ValueError


def _json_text(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _unusable() -> ServiceError:
    return ServiceError(Reason.LLM_UNUSABLE)
