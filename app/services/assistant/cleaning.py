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
    Night,
    PastDays,
    PastMonths,
    PastWeeks,
    Period,
    WholeYear,
)
from app.services.assistant.text import fold_dashes

# "*" and "`" are formatting, and the answer is plain text. What is in braces stays: a
# malformed reference must not become a right one.
_FORMATTING = re.compile(
    r"(?P<braces>\{[^{}\n]*\})|[*`]+|^ *#+ +", re.IGNORECASE | re.MULTILINE
)
_REPEATED_UNIT = re.compile(
    r"\{(?P<name>[a-z_]+)\}(?P<unit> ?(?:%|mmol/L|ммоль/л))(?!\w)"
)
# Both numbers have their noun, as in "2 measurements". But the model wrote it again,
# also as "readings", and "{too_few} of the period", as if it was a share.
_NEEDLESS_AFTER_COUNT = re.compile(
    rf"(?:(?<={{{FactKind.TOO_FEW}}})|(?<={{{FactKind.MEASUREMENT_COUNT}}}))"
    r"(?: (?:(?:blood )?(?:glucose |sugar )?"
    r"(?:measurements?|readings?|records?|entries|tests?|checks?|data points?|values?)"
    r"|(?:измерени[йяе]|замер(?:ов|а)?|показани[йяе]|запис(?:ей|и|ь)|значени[йяе]"
    r"|данных)(?: о (?:глюкозе|сахаре))?)(?!\w))?"
    r"(?: (?:of|in|for) the period(?!\w)| периода(?!\w))?",
    re.IGNORECASE,
)
# «Всего 3 измерения» can mean "only 3".
_NEEDLESS_BEFORE_COUNT = re.compile(
    rf"(?<!\w)всего (?={{{FactKind.MEASUREMENT_COUNT}}})", re.IGNORECASE
)
_DATES = f"{{{FactKind.PERIOD}}}"
_WORD = re.compile(r"\w+")
# Not "of" or "before", which would mean something else before a reference.
_BEGINNING = re.compile(
    r"\b(?:in|for|on|over|during|from|within|за|в|во|с|со|на|ночью) ", re.IGNORECASE
)

# The name of a kind in the tool. The reference has what the model means by it.
_KIND = re.compile(r"\bpast_(?:hours|days|weeks|months|years)\b(?: \(\{period\}\))?")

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
# "For last week" about the last 7 days, which is another period without "the". It gives
# way to the reference as well.
_SHORT_NAME = re.compile(r"\b(for|over|in) (?=last (?:week|month|year)\b)", re.I)
# «За прошлый месяц» in the same way about the last month.
_PREVIOUS = re.compile(
    r"\b(за) прошл(?P<ending>ый|ую)(?= (?:неделю|месяц|год)\b)", re.I
)
_LAST = {"ый": "последний", "ую": "последнюю"}
_COUNTED_BACK = PastDays | PastWeeks | PastMonths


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
    text = _NEEDLESS_AFTER_COUNT.sub("", text)
    text = _NEEDLESS_BEFORE_COUNT.sub("", text)
    if isinstance(period, _COUNTED_BACK):
        text = _SHORT_NAME.sub(r"\1 the ", text)
        text = _PREVIOUS.sub(
            lambda match: f"{match[1]} {_LAST[match['ending'].lower()]}", text
        )
    if FactKind.PERIOD in facts and _DATES not in text:
        text = _add_dates(text, period)
    if is_named_by_reference(period):
        # "For past_months", because it was told not to write "the last 3 months".
        text = _KIND.sub(_DATES, text)
        text = _leave_out_name(text, period, russian=russian)
        text = _DOUBLED.sub(_leave_out_first, text)
    text = _NEEDLESS_IN.sub(_leave_out_in, text)
    text = text.strip()
    return text[:1].upper() + text[1:]


def _leave_out_in(match: re.Match[str]) -> str:
    following = match["next"]
    return following.capitalize() if match["in"][0].isupper() else following


def _leave_out_first(match: re.Match[str]) -> str:
    name = match[1].lower()
    return name.capitalize() if match[0][0].isupper() else name


def _add_dates(text: str, period: Period) -> str:
    """Write "in November ({period})" for "in November"."""
    folded = fold_dashes(text)
    for word in _WORD.finditer(folded):
        found = match_named_period(folded, word.start())
        if found is None or not _is_own(found[0], period):
            continue

        # The point can belong to "Nov." as well as to the sentence.
        end = found[1] - text[: found[1]].endswith(".")
        # Something else may already stand in its place.
        if text[end:].lstrip().startswith("("):
            return text
        return f"{text[:end]} ({_DATES}){text[end:]}"

    return text


def _leave_out_name(text: str, period: Period, *, russian: bool) -> str:
    """Write "in {period}" for "in the last 7 days ({period})".

    Also for "in the last 7 days for {period}".
    """
    folded = fold_dashes(text)
    parts = []
    position = 0
    for match in re.finditer(r" (?:\(\{period\}\)|(?:за|for|in) \{period\})", text):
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
        if found and found[1] == end and _is_own(found[0], period):
            return word.start()

    return None


def _is_own(named: Period | None, period: Period) -> bool:
    return named is not None and is_same(named, period)
