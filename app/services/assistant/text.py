"""What the searches in questions and answers share."""

import re

NUMBER = r"\d+(?:[.,]\d+)?"

_CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[ ,]\d{3})+(?![\d.,]*\d)")


def normalise(text: str) -> str:
    """Leave out formatting and thousands separators."""
    # Long runs of spaces would also make the search very slow.
    text = re.sub(r"[ \t\u00a0\u202f]+", " ", re.sub(r"[*_`]", "", text))
    return _THOUSANDS.sub(lambda match: re.sub(r"\D", "", match[0]), text)


def is_russian(text: str) -> bool:
    return _CYRILLIC.search(text) is not None


def to_float(number: str) -> float:
    return float(number.replace(",", "."))
