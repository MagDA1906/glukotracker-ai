"""Leaves out of an answer what the model repeats although a reference has it."""

import re
from collections.abc import Sequence

from app.services.assistant.facts import (
    Facts,
    is_named_by_reference,
    name_by_reference,
)
from app.services.assistant.period_names import is_same, match_named_period
from app.services.assistant.periods import Dates, Period, WholeYear
from app.services.assistant.text import fold
from app.services.assistant.values import Statistic

# "*" and "`" are formatting, and the answer is plain text. What is in braces stays: a
# malformed reference must not become a right one.
_FORMATTING = re.compile(
    r"(?P<braces>\{[^{}\n]*\})|[*`]+|^ *#+ +", re.IGNORECASE | re.MULTILINE
)
_REPEATED_UNIT = re.compile(
    r"\{(?P<name>[a-z0-9_]+)\}"
    r"(?P<unit> ?(?:%|mmol/L|ммоль/л)| (?P<measurements>измерени\w+|measurements?))"
    r"(?!\w)"
)
# Not "of" or "before", which would mean something else before a reference.
_PREPOSITION = re.compile(
    r"(?:in|for|on|over|during|from|within|за|в|во|с|со|на) ", re.IGNORECASE
)


def clean(text: str, facts: Facts, *, periods: Sequence[Period], russian: bool) -> str:
    """Leave out formatting, repeated units and repeated names of periods.

    The model wrote a unit after a value, and the name of a period such as "the last 7
    days" before its reference, even after it was told not to. They are left out only
    if they are the same, so nothing else can be meant.
    """

    def without_unit(match: re.Match[str]) -> str:
        fact = facts.get(match["name"])
        repeats = fact is not None and (
            # In another form of the word: "8640 измерений измерения".
            fact.measure is Statistic.MEASUREMENT_COUNT
            if match["measurements"]
            else fact.text.endswith(match["unit"].strip())
        )
        return f"{{{match['name']}}}" if repeats else match[0]

    text = _FORMATTING.sub(lambda match: match["braces"] or "", text)
    text = _REPEATED_UNIT.sub(without_unit, text)
    for number, period in enumerate(periods, start=1):
        if is_named_by_reference(period):
            text = _leave_out_name(text, number, period, russian=russian)
    return text.strip()


def _leave_out_name(text: str, number: int, period: Period, *, russian: bool) -> str:
    """Write "in {p1}" for "in the last 7 days ({p1})"."""
    folded = fold(text)
    parts = []
    position = 0
    for match in re.finditer(rf" \(\{{p{number}\}}\)", text):
        start = _find_name(folded, position, match.start(), period)
        if start is None:
            continue

        if isinstance(period, Dates | WholeYear):
            # "From 5 to 12 November" has words that do not fit the dates.
            name = name_by_reference(number, russian=russian)
            if text[start].isupper():
                name = name.capitalize()
        else:
            preposition = text[start:].split(" ", 1)[0]
            name = f"{preposition} {{p{number}}}"
        parts += [text[position:start], name]
        position = match.end()

    return "".join([*parts, text[position:]])


def _find_name(text: str, start: int, end: int, period: Period) -> int | None:
    """Return where the name of the period begins that ends there."""
    for word in _PREPOSITION.finditer(text, start, end):
        if word.start() and text[word.start() - 1].isalnum():
            continue
        found = match_named_period(text, word.start())
        if found and found[1] == end and found[0] and is_same(found[0], period):
            return word.start()

    return None
