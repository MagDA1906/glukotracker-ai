"""What the searches for numbers and for lengths of time in a text share."""

import re

NUMBER = r"\d+(?:[.,]\d+)?"

_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[ ,]\d{3})+(?![\d.,]*\d)")


def normalise(text: str) -> str:
    """Leave out formatting and thousands separators."""
    # Long runs of spaces would also make the search very slow.
    text = re.sub(r"[ \t\u00a0\u202f]+", " ", re.sub(r"[*_`]", "", text))
    return _THOUSANDS.sub(lambda match: re.sub(r"\D", "", match[0]), text)


def to_float(number: str) -> float:
    return float(number.replace(",", "."))
