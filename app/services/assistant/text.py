"""What the readers of questions and the writers of answers share."""

import re

CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def is_russian(text: str) -> bool:
    return CYRILLIC.search(text) is not None


def fold(text: str) -> str:
    """Leave one spelling of what has several. The length stays the same."""
    text = text.replace("ё", "е").replace("Ё", "Е").replace("’", "'")
    return re.sub("[‐‑−]", "-", text)


def fold_dashes(text: str) -> str:
    """Leave one dash, where it is no punctuation. The length stays the same."""
    return re.sub("[‒–—]", "-", fold(text))


def blank(match: re.Match[str]) -> str:
    return " " * len(match[0])
