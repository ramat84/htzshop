import unicodedata
from typing import Final

SINGLE_JOINERS: Final[frozenset[str]] = frozenset(
    "\u0027\u0060\u00b4\u055a\u05f3\u2018\u2019\u201a\u201b\u2032\uff07"
)
DOUBLE_JOINERS: Final[frozenset[str]] = frozenset(
    "\u0022\u05f4\u201c\u201d\u201e\u201f\u2033\uff02"
)
JOINERS: Final[frozenset[str]] = SINGLE_JOINERS | DOUBLE_JOINERS
DIGITS_AND_SPACE: Final[frozenset[str]] = frozenset("0123456789 ")
LETTER_CATEGORIES: Final[frozenset[str]] = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo"})
MARK_CATEGORIES: Final[frozenset[str]] = frozenset({"Mn", "Mc"})
BLANK_LETTERS: Final[frozenset[str]] = frozenset("\u115f\u1160\u3164\uffa0")
INVISIBLE_MARKS: Final[frozenset[str]] = frozenset("\u034f\u17b4\u17b5")
KANA_MARKS: Final[frozenset[str]] = frozenset("\u3099\u309a")
GENERAL_MARK_SCRIPTS: Final[frozenset[str]] = frozenset({"LATIN", "GREEK", "CYRILLIC"})
KANA_SCRIPTS: Final[frozenset[str]] = frozenset({"HIRAGANA", "KATAKANA"})
LINE_CATEGORIES: Final[frozenset[str]] = frozenset({"Zl", "Zp"})


def filter_text(text: str) -> str:
    source: str = unicodedata.normalize("NFC", text)
    output: list[str] = []
    base: str = ""
    position: int = 0
    while position < len(source):
        character: str = source[position]
        if character in JOINERS:
            end: int = _joiner_run_end(source, position)
            joins: bool = (
                bool(base)
                and _is_joiner_run(source[position:end])
                and _is_letter(source[end : end + 1])
            )
            output.append("" if joins else " ")
            base = ""
            position = end
            continue
        if _is_letter(character):
            base = character
        elif character in DIGITS_AND_SPACE:
            base = ""
        elif not _belongs(character, base):
            character = " "
            base = ""
        output.append(character)
        position += 1
    return unicodedata.normalize("NFC", " ".join("".join(output).split()))


def clean_catalog_text(text: str, limit: int) -> str:
    visible: str = "".join(" " if _is_control(character) else character for character in text)
    return " ".join(visible.split())[:limit]


def name_key(text: str) -> str:
    return filter_text(text).casefold()


def _joiner_run_end(source: str, start: int) -> int:
    end: int = start
    while end < len(source) and source[end] in JOINERS:
        end += 1
    return end


def _is_joiner_run(run: str) -> bool:
    return len(run) == 1 or (len(run) == 2 and run[0] == run[1] and run[0] in SINGLE_JOINERS)


def _is_letter(character: str) -> bool:
    return (
        character != ""
        and unicodedata.category(character) in LETTER_CATEGORIES
        and character not in BLANK_LETTERS
    )


def _belongs(mark: str, base: str) -> bool:
    if not base or unicodedata.category(mark) not in MARK_CATEGORIES:
        return False
    mark_name: str = unicodedata.name(mark, "")
    if not mark_name or mark in INVISIBLE_MARKS or "VARIATION SELECTOR" in mark_name:
        return False
    words: list[str] = mark_name.split(" ")
    base_script: str = unicodedata.name(base, "").split(" ")[0]
    if words[0] != "COMBINING":
        return words[0] == base_script
    if "\u0300" <= mark <= "\u036f":
        return base_script in GENERAL_MARK_SCRIPTS
    if mark in KANA_MARKS:
        return base_script in KANA_SCRIPTS
    return words[1] == base_script


def _is_control(character: str) -> bool:
    category: str = unicodedata.category(character)
    return category.startswith("C") or category in LINE_CATEGORIES
