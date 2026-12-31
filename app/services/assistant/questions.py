"""Looks for the period of a question, without the model.

A model read "up to yesterday" as all data, and nothing in its answer showed it. So the
period is read twice: here, and by the model. Neither reading is enough alone. What the
question asks for, and every word that says nothing about time, is left to the model.
"""

import re
import unicodedata

from app.services.assistant.filters import names_part_of_time
from app.services.assistant.period_names import match_asked_period
from app.services.assistant.periods import AllData, Night, Period
from app.services.assistant.text import blank, fold_dashes
from app.services.assistant.vocabulary import DOUBTFUL_WORDS

# In place of every letter of a period, so that positions stay the same.
_MARK = "\x02"
_GREETING = re.compile(
    r"\bgood\s+(?:morning|afternoon|evening|night|day)\b"
    r"|\bдобр(?:ое|ого)\s+утр[оа]\b|\bдобр(?:ый|ого)\s+(?:день|дня|вечера?)\b"
    r"|\b(?:доброй|спокойной)\s+ночи\b",
    re.IGNORECASE,
)
# Next to a period they change it: "since November", "по вчера", "не за ноябрь". In
# "с 5 по 12 ноября" they are a part of its wording.
_CHANGED = re.compile(
    r"(?<!\w)(?:from|to|by|as|of|not|around|through|beyond|some|most|roughly|approximately"
    r"|с|со|от|по|к|ко|не|около|примерно|через|вокруг)"
    rf" {_MARK}+"
    # "A week or two", "за день-два", "за месяц с небольшим".
    rf"|{_MARK}+(?:-\w+"
    r"|,? (?:or \w+|plus|and a (?:half|bit)|или \w+|плюс|с \w+им)(?!\w))",
    re.IGNORECASE,
)
# "Usually at night" is about many nights.
_USUALLY = re.compile(
    r"(?<!\w)(?:usual\w*|typical\w*|normally|generally|regular\w*|обычн\w+|типичн\w+"
    r"|как правило|регулярн\w+)(?!\w)",
    re.IGNORECASE,
)
_COMPARED = re.compile(
    rf"(?<!\w)(?:compar\w+|сравн\w+|vs|versus)(?!\w)|(?<!\w)(?:than|чем) {_MARK}",
    re.IGNORECASE,
)
_OWN_LIMIT = re.compile(
    r"(?:(?<!\w)(?:above|over|below|under|than|between|from|выше|ниже|больше|меньше"
    r"|более|менее|свыше|чем|между|от)|[<>])\W*[0-9]",
    re.IGNORECASE,
)
# Not the one in "HbA1c".
_NUMBER = re.compile(r"(?<![^\W\d_])[0-9][\w.,:/-]*(?<![.,:])")


class QuestionError(ValueError):
    """The question cannot be answered without guessing."""


class NotUnderstoodError(QuestionError):
    """These parts say something about time, but not which period is meant."""

    def __init__(self, parts: list[str]) -> None:
        super().__init__("Period not understood")
        self.parts = parts


class SeveralPeriodsError(QuestionError):
    """It names more than one period, or compares one with something."""


class PartOfTimeError(QuestionError):
    """It is about only some of the time in a period."""


class OwnLimitsError(QuestionError):
    """It has a limit of its own, such as "above 8"."""


def read_period(question: str) -> Period:
    """Return all data if nothing in the question is about time."""
    text = _GREETING.sub(blank, _normalise(question))
    periods, rest = _find_periods(text)

    # "At night in November" is about many nights.
    is_repeated = Night(kind="night") in periods and (
        len(periods) > 1 or _USUALLY.search(rest) is not None
    )
    if is_repeated or names_part_of_time(rest):
        raise PartOfTimeError("Part of the time")
    if _OWN_LIMIT.search(rest):
        raise OwnLimitsError("Own limits")
    if len(periods) > 1 or (periods and _COMPARED.search(rest)):
        raise SeveralPeriodsError("Several periods")

    doubtful = sorted(
        match.span()
        for pattern in (DOUBTFUL_WORDS, _CHANGED, _NUMBER)
        for match in pattern.finditer(rest)
    )
    if doubtful:
        parts = [text[start:end] for start, end in doubtful]
        raise NotUnderstoodError(list(dict.fromkeys(parts)))

    return periods[0] if periods else AllData(kind="all_data")


def _find_periods(text: str) -> tuple[list[Period], str]:
    """Return each period once, and the text with marks in place of them."""
    periods: list[Period] = []
    rest = ""
    position = 0
    while position < len(text):
        is_inside_word = position > 0 and text[position - 1].isalnum()
        found = None if is_inside_word else match_asked_period(text, position)
        if found is None:
            rest += text[position]
            position += 1
            continue

        period, end = found
        if period is None:
            raise NotUnderstoodError([text[position:end]])
        periods.append(period)
        rest += _MARK * (end - position)
        position = end

    return list(dict.fromkeys(periods)), rest


def _normalise(question: str) -> str:
    text = unicodedata.normalize("NFC", question)
    return re.sub(r"\s+", " ", fold_dashes(text))
