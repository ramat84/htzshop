import json
from typing import Never

from .contracts import ApiRejection


def _unique_object(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_: str) -> Never:
    raise ValueError("Invalid JSON constant")


def decode_query(body: bytes, *, max_chars: int) -> str:
    try:
        data: object = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
        if not isinstance(data, dict) or data.keys() != {"q"}:
            raise ValueError("Invalid search shape")
        query: object = data["q"]
        if not isinstance(query, str):
            raise ValueError("Invalid query type")
        query.encode("utf-8")
    except (ValueError, RecursionError):
        raise ApiRejection(400) from None
    if len(query) > max_chars:
        raise ApiRejection(422)
    return query


def filter_query(query: str) -> str:
    return "".join(
        character
        for character in query
        if character.isalpha() or "0" <= character <= "9" or character == " "
    )
