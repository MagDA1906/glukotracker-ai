"""Repairs what is certain in an answer, before it is checked.

What the model repeats although a reference has it is left out, and the dates of the
period are added to its name.
"""

import re

from app.services.assistant.facts import (
    FactKind,
    Facts,
    is_named_by_reference,
    name_by_reference,
)
from app.services.assistant.period_names import is_same, match_named_period
from app.services.assistant.periods import (
    Dates,
    LastDays,
    LastMonths,
    LastWeeks,
    Night,
    Period,
    WholeYear,
)
from app.services.assistant.text import fold

# "*" and "`" are formatting, and the answer is plain text. What is in braces stays: a
# malformed reference must not become a right one.
_FORMATTING = re.compile(
    r"(?P<braces>\{[^{}\n]*\})|[*`]+|^ *#+ +", re.IGNORECASE | re.MULTILINE
)
_REPEATED_UNIT = re.compile(
    r"\{(?P<name>[a-z_]+)\}(?P<unit> ?(?:%|mmol/L|ммоль/л))(?!\w)"
)
_DATES = f"{{{FactKind.PERIOD}}}"
_WORD = re.compile(r"\w+")
# Not "of" or "before", which would mean something else before a reference.
_BEGINNING = re.compile(
    r"\b(?:in|for|on|over|during|from|within|за|в|во|с|со|на|ночью) ", re.IGNORECASE
)

# "За за {period}" and "за период за {period}", because it was told to write the last
# two words.
_DOUBLED = re.compile(
    r"\b(?:за|в|for|in|on)(?: (?:the )?(?:period|период))? ((?:за|for) \{period\})",
    re.IGNORECASE,
)

# "In last week"
_NEEDLESS_IN = re.compile(
    r"\b(?P<in>in) (?P<next>yesterday|today|last|this)"
    r"(?= \(\{period\}\)| (?:night|week|month|year)\b)",
    re.IGNORECASE,
)
# "For last week" about the last 7 days. It gives way to the reference as well.
_SHORT_NAMES = {
    LastDays(kind="last_days", n=7): "previous_week",
    LastWeeks(kind="last_weeks", n=1): "previous_week",
    LastMonths(kind="last_months", n=1): "previous_month",
    LastMonths(kind="last_months", n=12): "previous_year",
}


def clean(text: str, facts: Facts, *, period: Period, russian: bool) -> str:
    """Leave out formatting, repeated units and repeated names of the period.

    Asked about "the last 48 hours", the model wrote just this name and no reference,
    also after a correction. The name is that of the period, so its dates are added.

    The model wrote a unit after a value, and the name of a period such as "the last 7
    days" before its reference, even after it was told not to. They are left out only
    if they are the same, so nothing else can be meant.
    """

    def without_unit(match: re.Match[str]) -> str:
        fact = facts.get(match["name"])
        repeats = fact is not None and fact.text.endswith(match["unit"].strip())
        return f"{{{match['name']}}}" if repeats else match[0]

    text = _FORMATTING.sub(lambda match: match["braces"] or "", text)
    text = _REPEATED_UNIT.sub(without_unit, text)
    if FactKind.PERIOD in facts and _DATES not in text:
        text = _add_dates(text, period)
    if is_named_by_reference(period):
        text = _leave_out_name(text, period, russian=russian)
        text = _DOUBLED.sub(_leave_out_first, text)
    text = _NEEDLESS_IN.sub(_leave_out_in, text)
    return text.strip()


def _leave_out_in(match: re.Match[str]) -> str:
    following = match["next"]
    return following.capitalize() if match["in"][0].isupper() else following


def _leave_out_first(match: re.Match[str]) -> str:
    name = match[1].lower()
    return name.capitalize() if match[0][0].isupper() else name


def _add_dates(text: str, period: Period) -> str:
    """Write "in November ({period})" for "in November"."""
    folded = re.sub("[‒–—]", "-", fold(text))
    for word in _WORD.finditer(folded):
        found = match_named_period(folded, word.start())
        if found is None or not _names(found[0], period):
            continue

        # The point can belong to "Nov." as well as to the sentence.
        end = found[1] - text[: found[1]].endswith(".")
        # Something else may already stand in its place.
        if text[end:].lstrip().startswith("("):
            return text
        return f"{text[:end]} ({_DATES}){text[end:]}"

    return text


def _leave_out_name(text: str, period: Period, *, russian: bool) -> str:
    """Write "in {period}" for "in the last 7 days ({period})"."""
    folded = re.sub("[‒–—]", "-", fold(text))
    parts = []
    position = 0
    for match in re.finditer(r" \(\{period\}\)", text):
        start = _find_name(folded, position, match.start(), period)
        if start is None:
            continue

        if isinstance(period, Dates | Night | WholeYear):
            # "From 5 to 12 November" has words that do not fit the dates.
            name = name_by_reference(russian=russian)
            if text[start].isupper():
                name = name.capitalize()
        else:
            preposition = text[start:].split(" ", 1)[0]
            name = f"{preposition} {{period}}"
        parts += [text[position:start], name]
        position = match.end()

    return "".join([*parts, text[position:]])


def _find_name(text: str, start: int, end: int, period: Period) -> int | None:
    """Return where the name of the period begins that ends there."""
    for word in _BEGINNING.finditer(text, start, end):
        found = match_named_period(text, word.start())
        if found and found[1] == end and _names(found[0], period):
            return word.start()

    return None


def _names(named: Period | None, period: Period) -> bool:
    if named is None:
        return False
    return is_same(named, period) or named.kind == _SHORT_NAMES.get(period)
