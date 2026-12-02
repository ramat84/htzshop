import json
from collections.abc import Sequence
from enum import Enum
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from llm_api.web_api import Product

MAX_ENVELOPE_BYTES: Final[int] = 262144
RESULTS_END: Final[bytes] = b"]}"
SEPARATOR: Final[bytes] = b","

type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]


class Outcome(Enum):
    FOUND = (200, "נמצאו תוצאות: אלה המוצרים שמתאימים לחיפוש.")
    IRRELEVANT = (
        400,
        "החיפוש לא מתאים: "
        "כאן אפשר לחפש מוצרים בלבד. "
        "מומלץ לכתוב שם של מוצר, "
        "קטגוריה או תיאור של הצורך. "
        "דוגמאות לחיפוש: "
        '"iPhone 16", '
        '"שואב אבק אלחוטי", '
        '"מתנה למי שאוהב לבשל", '
        '"משהו לניקוי שיער כלבים מהספה".',
    )
    NO_RESULTS = (
        404,
        "לא נמצאו תוצאות: "
        "אין מוצרים שמתאימים לחיפוש. "
        "אפשר לנסות מילים אחרות או תיאור כללי יותר.",
    )
    UNKNOWN_PATH = (404, "לא נמצא: הכתובת המבוקשת אינה קיימת.")
    METHOD_NOT_ALLOWED = (405, "הפעולה אינה נתמכת: יש לשלוח את החיפוש בשיטת POST.")
    BODY_TIMEOUT = (408, "הבקשה התעכבה: תוכן הבקשה לא הגיע בזמן. אפשר לנסות שוב.")
    BODY_TOO_LARGE = (413, "הבקשה גדולה מדי: יש לקצר את הבקשה.")
    UNSUPPORTED_MEDIA_TYPE = (415, "סוג תוכן לא נתמך: יש לשלוח JSON בקידוד UTF-8, ללא דחיסה.")
    INVALID_REQUEST = (422, "בקשה לא תקינה: יש לשלוח שדה טקסט אחד בשם q, באורך של עד 200 תווים.")
    RATE_LIMITED = (429, "יותר מדי בקשות: יש להמתין מעט ולנסות שוב.")
    SERVER_ERROR = (500, "שגיאת שרת: לא ניתן להשלים את החיפוש כרגע. אפשר לנסות שוב מאוחר יותר.")
    OVERLOADED = (503, "השירות עמוס: יש להמתין מעט ולנסות שוב.")

    def __init__(self, status: int, text: str) -> None:
        self.status: int = status
        self.text: str = text


MESSAGE_OUTCOMES: Final[frozenset[Outcome]] = frozenset({Outcome.FOUND, Outcome.NO_RESULTS})


class AnswerTooLarge(Exception):
    pass


def _encode(value: JsonValue) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def _empty_envelope(outcome: Outcome) -> bytes:
    return _encode(
        {"status_code": outcome.status, "status_text": outcome.text, "results": []}
    )


EMPTY_ENVELOPES: Final[dict[Outcome, bytes]] = {
    outcome: _empty_envelope(outcome) for outcome in Outcome
}


def envelope(
    outcome: Outcome, results: Sequence[Product] = (), message: str = ""
) -> bytes:
    empty: bytes = EMPTY_ENVELOPES[outcome]
    if message and outcome in MESSAGE_OUTCOMES:
        empty = _encode({
            "status_code": outcome.status,
            "status_text": outcome.text,
            "message": message,
            "results": [],
        })
    if outcome is not Outcome.FOUND or not results:
        return empty
    products: bytes = _fitting_products(results, MAX_ENVELOPE_BYTES - len(empty))
    return empty.removesuffix(RESULTS_END) + products + RESULTS_END


def public_product(product: Product) -> Product:
    match product:
        case {"id": int() | str(), "name": str(), "price": int(), "image_url": str()} if (
            not isinstance(product["id"], bool) and not isinstance(product["price"], bool)
        ):
            return {field: product[field] for field in ("id", "name", "price", "image_url")}
        case _:
            raise ValueError


def _fitting_products(results: Sequence[Product], limit: int) -> bytes:
    encoded: list[bytes] = []
    size: int = -len(SEPARATOR)
    for product in results:
        text: bytes = _encode(product)
        size += len(SEPARATOR) + len(text)
        if size > limit:
            break
        encoded.append(text)
    if not encoded:
        raise AnswerTooLarge
    return SEPARATOR.join(encoded)
