"""Finds the values that an answer states, and those the backend did not give."""

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any, Literal

from app.services.assistant.durations import leave_out_lengths
from app.services.assistant.text import NUMBER, normalise, to_float

_YEAR = r"(?:19|20)\d\d\b"
_MONTH = (
    r"(?:(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр"
    r")[а-яё]*"
    r"|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b)"
)
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th|-?го|-?е)?"
_TO = r" ?(?:[-–—]|and\b|to\b|и\b|по\b|до\b) ?"
# A dash with spaces separates a label and its value: "2026 – 7.4 mmol/L".
_VALUE_TO = r"(?:[-–—]| (?:and|to|и|до) )"
_GLUCOSE_UNIT = r"(?:mmol|ммоль|mg\b|мг\b)"
_COUNTED = r"(?:measurements?\b|readings?\b|измерени|замер|показани)"
_UNIT = (
    rf"(?: ?\(?{_GLUCOSE_UNIT}| ?(?:%|процент|per ?cent|p\.? ?p\b|п\.? ?п\b)"
    rf"| ?(?:(?:total|valid|blood|glucose|sugar|sensor) )*{_COUNTED})"
)
_TIME_UNIT = (
    r" ?(?:second|minute|min\b|hour|h\b|day|week|month|year"
    r"|секунд|мин\b|минут|час|ч\b|день|дн|сут|недел|месяц|год|лет\b)"
)
_IS = r"(?:[:=|–—-]|(?:is|was|of|было|составля\w+|составил\w*)\b) ?[-–−]?"
_ABOUT = r"(?:(?:about|around|approximately|примерно|около) )?"
# A length of time, or the marker of a list.
_NOT_A_COUNT = rf"(?![.,]?\d|{_TIME_UNIT}|\) \w)"

# These are not values. They are removed first, because a day can stand next to a word
# that a value stands next to as well.
_NOT_VALUES = re.compile(
    # The markers of a list.
    r"^ ?\d{1,2}[.)] "
    # Dates and times.
    r"|\d{4}-\d\d-\d\d(?:T[\d:.]+(?:Z|[+-]\d\d:\d\d)?)?"
    r"|(?<![\d.,])\d{1,2}[./](?:\d{1,2}[./])?\d{4}\b"
    r"|(?<![\d.,])\d{1,2}[./]\d{1,2}[./]\d\d\b"
    r"|(?<![\d.,])\d{1,2}:\d\d(?::\d\d)?"
    rf"|(?<![\d.,])(?:{_DAY}{_TO})?{_DAY}\s+(?:of\s+)?{_MONTH}(?:,?\s+{_YEAR})?"
    rf"|\b{_MONTH}(?:\s+{_DAY}(?:{_TO}{_DAY})?(?!\d|[.,]\d|{_UNIT}))?(?:,?\s+{_YEAR})?"
    rf"|\b(?:in|for|during|в|за)\s+{_YEAR}",
    re.IGNORECASE | re.MULTILINE,
)
_VALUE = re.compile(
    # "7.4 mmol/L", "26 %" or "96 measurements"
    rf"(?<![\d.,])(?P<with_unit>{NUMBER})(?={_UNIT})"
    # "3–13 mmol/L" or "from 3 to 13 mmol/L"
    rf"|(?<![\d.,])(?!{_YEAR})(?P<range_start>{NUMBER})(?={_VALUE_TO}{NUMBER}{_UNIT})"
    # "Mean (mmol/L): 9", but not what follows "7.4 mmol/L"
    rf"|(?<!\d)(?<!\d )(?<!\d\()(?<!\d \(){_GLUCOSE_UNIT}(?:/\w+)?\)? ?[:=|–—] ?"
    rf"(?!{_YEAR})(?P<after_unit>{NUMBER})\b{_NOT_A_COUNT}"
    # "Number of measurements in November: 96" or "measurements (96)"
    rf"|{_COUNTED}[^\d\n.:=|–—-]{{0,40}}{_IS} ?(?P<count>\d+)\b{_NOT_A_COUNT}"
    rf"|{_COUNTED}\w* \((?P<count_in_brackets>\d+)\)"
    # "The difference is 2", because its unit is often left out.
    rf"|(?:difference|spread|разниц\w*|разброс\w*) ?(?:{_IS} ?)?{_ABOUT}"
    rf"(?P<difference>{NUMBER})\b{_NOT_A_COUNT}"
    r"|(?<![\d.,])(?P<decimal>\d+[.,]\d+)(?![.,]?\d)",
    re.IGNORECASE,
)
# 05.12 without a unit and a year can be a day.
_DAY_AND_MONTH = re.compile(r"(?:0?[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])")


# What follows a value, or the first one of "3 to 13 mmol/L".
_GLUCOSE_FOLLOWS = re.compile(
    rf"(?:{_VALUE_TO}{NUMBER})? ?\(?{_GLUCOSE_UNIT}", re.IGNORECASE
)


# None if the text does not tell.
Kind = Literal["glucose", "percentage or count"] | None


@dataclass(frozen=True)
class Value:
    text: str
    kind: Kind

    @property
    def number(self) -> float:
        return to_float(self.text)


def find_values(answer: str) -> list[Value]:
    """Return the glucose values, percentages and numbers of measurements in a text.

    Other numbers count only with decimals or as a difference: whole ones can be days
    or lengths of periods. Thousands separators are left out, and so are lengths of
    time in hours or minutes, which are checked on their own.
    """
    text = _NOT_VALUES.sub(" ; ", leave_out_lengths(normalise(answer)))

    values = []
    for match in _VALUE.finditer(text):
        group = match.lastgroup or ""
        value = match[group]
        if group != "with_unit" and _DAY_AND_MONTH.fullmatch(value):
            continue
        values.append(Value(value, _kind_of(group, text, match.end())))

    return values


def _kind_of(group: str, text: str, end: int) -> Kind:
    if group in ("difference", "decimal"):
        return None
    if group == "after_unit" or (
        group in ("with_unit", "range_start") and _GLUCOSE_FOLLOWS.match(text, end)
    ):
        return "glucose"

    return "percentage or count"


def find_own_numbers(answer: str, known: Collection[float]) -> list[str]:
    """Return the values in the answer that are not known, each of them once.

    A value that the model calculated is missed if it equals a known one or is
    written in words.
    """
    own = [value.text for value in find_values(answer) if value.number not in known]
    return list(dict.fromkeys(own))


def numbers_in_text(text: str) -> set[float]:
    return {to_float(number) for number in re.findall(NUMBER, text)}


def numbers_in_results(results: Iterable[Any]) -> set[float]:
    """Return every number in results of tools, however deep it is."""
    numbers: set[float] = set()
    for item in results:
        match item:
            case bool():
                pass
            case int() | float():
                numbers.add(float(item))
            case dict():
                numbers |= numbers_in_results(item.values())
            case list():
                numbers |= numbers_in_results(item)

    return numbers
