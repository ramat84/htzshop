import asyncio
import json
import re
from typing import Final, NoReturn

from starlette.types import Message, Receive

from llm_api.client_address import RawHeaders, header_values
from llm_api.errors import ApiError, ClientDisconnected, Reason
from llm_api.messages import JsonValue, Outcome

MAX_BODY_BYTES: Final[int] = 4096
MAX_QUERY_LENGTH: Final[int] = 200
CONTENT_TYPE: Final[re.Pattern[bytes]] = re.compile(
    rb'application/json[ \t]*(?:;[ \t]*charset=(?:utf-8|"utf-8")[ \t]*)?', re.IGNORECASE
)
CONTENT_LENGTH: Final[re.Pattern[bytes]] = re.compile(rb"[0-9]+")


def check_content_headers(headers: RawHeaders) -> None:
    types: list[bytes] = header_values(headers, b"content-type")
    encodings: list[bytes] = header_values(headers, b"content-encoding")
    if len(types) != 1 or not CONTENT_TYPE.fullmatch(types[0]):
        raise ApiError(Outcome.UNSUPPORTED_MEDIA_TYPE, Reason.MEDIA_TYPE)
    if encodings and [value.lower() for value in encodings] != [b"identity"]:
        raise ApiError(Outcome.UNSUPPORTED_MEDIA_TYPE, Reason.MEDIA_TYPE)
    _check_content_length(header_values(headers, b"content-length"))


async def read_body(receive: Receive, deadline: float) -> bytes:
    body: bytearray = bytearray()
    more_body: bool = True
    try:
        async with asyncio.timeout_at(deadline):
            while more_body:
                message: Message = await receive()
                if message["type"] == "http.disconnect":
                    raise ClientDisconnected
                chunk: bytes = message.get("body", b"")
                if len(body) + len(chunk) > MAX_BODY_BYTES:
                    raise ApiError(Outcome.BODY_TOO_LARGE, Reason.BODY_TOO_LARGE)
                body += chunk
                more_body = message.get("more_body", False)
    except TimeoutError:
        raise ApiError(Outcome.BODY_TIMEOUT, Reason.BODY_TIMEOUT) from None
    return bytes(body)


def parse_query(body: bytes) -> str:
    try:
        value: object = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_fields,
            parse_constant=_refuse_constant,
        )
        match value:
            case {"q": str(query)} if len(value) == 1 and len(query) <= MAX_QUERY_LENGTH:
                query.encode("utf-8")
                return query
    except ValueError, RecursionError:
        pass
    raise ApiError(Outcome.INVALID_REQUEST, Reason.INVALID_REQUEST)


def _check_content_length(lengths: list[bytes]) -> None:
    if not lengths:
        return
    if len(lengths) > 1 or not CONTENT_LENGTH.fullmatch(lengths[0]):
        raise ApiError(Outcome.INVALID_REQUEST, Reason.LENGTH)
    digits: bytes = lengths[0].lstrip(b"0")
    if len(digits) > len(str(MAX_BODY_BYTES)) or int(digits or b"0") > MAX_BODY_BYTES:
        raise ApiError(Outcome.BODY_TOO_LARGE, Reason.BODY_TOO_LARGE)


def _unique_fields(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    fields: dict[str, JsonValue] = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _refuse_constant(_: str) -> NoReturn:
    raise ValueError
