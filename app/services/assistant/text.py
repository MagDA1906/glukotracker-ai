"""What the readers of questions and the writers of answers share."""

import re

CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def is_russian(text: str) -> bool:
    return CYRILLIC.search(text) is not None


def fold(text: str) -> str:
    """Leave one spelling of what has several. The length stays the same."""
    text = text.replace("ё", "е").replace("Ё", "Е").replace("’", "'")
    return re.sub("[‐‑−]", "-", text)
