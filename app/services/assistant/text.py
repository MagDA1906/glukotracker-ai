"""What the readers of questions and the writers of answers share."""

import re

_CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def is_russian(text: str) -> bool:
    return _CYRILLIC.search(text) is not None
