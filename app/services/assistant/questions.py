"""Reads the periods, limits and values of a question. The model has no part in this.

A model misread "с начала месяца" as all data, and nothing in its answer showed it. So
every word has to be understood here. Looking for suspicious words instead is not
enough: the wordings nobody thought of would be answered for another period.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from pydantic import TypeAdapter, ValidationError

from app.services.analytics.time_in_range import TargetRange
from app.services.assistant.periods import AllData, Dates, Month, Period, WholeYear
from app.services.assistant.values import (
    ABOVE_MARK,
    BELOW_MARK,
    BETWEEN_MARK,
    PERIOD_MARK,
    QuestionValues,
    Unclear,
    read_values,
)
from app.services.assistant.vocabulary import (
    COMPARE,
    CONNECTORS,
    LIMITS,
    PERIODS,
    PHRASES,
    WORDS,
    PhraseError,
)

# With both tools for each of them, as many as may run for a question.
MAX_PERIODS = 4

_ALL_DATA = AllData(period="all_data")
_PERIOD_ADAPTER: TypeAdapter[Period] = TypeAdapter(Period)
_SEPARATOR = re.compile(r"[\s.,:;!?()\"'«»„“”…-]+")
_WORD = re.compile(r"[^\s,;!?()\"«»„“”…]+")
_WITH = re.compile(r"(?:с|со) (?!начала)", re.IGNORECASE)
_COMPARED_WITH = re.compile(
    r"\b(?:than|to|with|vs|versus|чем|по сравнению)\W*$", re.IGNORECASE
)
_BETWEEN = re.compile(r"(?:between|между)\s", re.IGNORECASE)
_PREVIOUS = re.compile(r"\b(?:previous|предыдущ)", re.IGNORECASE)


@dataclass(frozen=True)
class QuestionScope:
    """What the question is about: at least one period, each of them once."""

    periods: tuple[Period, ...]
    target_range: TargetRange
    asked: QuestionValues


class QuestionError(ValueError):
    """The question cannot be answered without guessing."""


class NotUnderstoodError(QuestionError):
    """parts is empty if each word is known, but not what they mean together."""

    def __init__(self, parts: list[str]) -> None:
        super().__init__("Question not understood")
        self.parts = parts


class LimitsError(QuestionError):
    """The limits are not positive, or the lower one is not below the upper one."""


class UnclearValuesError(QuestionError):
    """The period is clear, but not which values are asked for."""

    def __init__(self, unclear: Unclear) -> None:
        super().__init__("Values not clear")
        self.unclear = unclear


@dataclass(frozen=True)
class _NamedPeriod:
    period: Period
    text: str
    # What stands between it and the period before.
    before: str

    @property
    def is_compared(self) -> bool:
        """Whether it is the second part of a comparison, as in "than in November"."""
        return _COMPARED_WITH.search(self.before) is not None or (
            # "с ноябрем", but not "с 5 по 12 ноября".
            _WITH.match(self.text) is not None and not isinstance(self.period, Dates)
        )


def read_question(question: str) -> QuestionScope:
    """Return all data if every word is understood and none names a period."""
    text = _normalise(question)
    named: list[_NamedPeriod] = []
    limits: dict[str, set[Decimal]] = {"lower_bound": set(), "upper_bound": set()}
    known: set[str] = set()
    unknown: list[str] = []
    # The question with marks instead of periods and limits.
    marked: list[str] = []
    position = after_period = after_unknown = 0

    while position < len(text):
        if separator := _SEPARATOR.match(text, position):
            marked.append(separator[0])
            position = separator.end()
            continue

        if found := _match_period(text, position):
            period, end = found
            before = text[after_period:position]
            named.append(_NamedPeriod(period, text[position:end], before))
            marked.append(PERIOD_MARK)
            position = after_period = end
            continue

        for pattern, read in LIMITS:
            if match := pattern.match(text, position):
                named_limits = read(match)
                for name, value in named_limits.items():
                    limits[name].add(value)
                marked.append(_mark_limits(named_limits))
                break
        else:
            match = _match_known(text, position)
            if match is not None:
                known.add(match[0].lower())
                marked.append(match[0])

        if match is None:
            match = _WORD.match(text, position)
            assert match is not None
            word = match[0].rstrip(".:'-").lower()
            # "за полгода" is named together, because "за" alone tells nothing.
            if unknown and text[after_unknown:position] == " ":
                unknown[-1] += f" {word}"
            else:
                unknown.append(word)
            after_unknown = position + len(word)

        position = match.end()

    if unknown:
        raise NotUnderstoodError(list(dict.fromkeys(unknown)))

    # "Average to November" is not about November.
    if "to" in known and known.isdisjoint(COMPARE):
        raise NotUnderstoodError([])

    # "Compare my average between 5 and 12 November" can mean two days or all of them.
    if not known.isdisjoint(COMPARE) and any(_BETWEEN.match(n.text) for n in named):
        raise NotUnderstoodError([])

    _check_together(named)
    periods = tuple(dict.fromkeys(name.period for name in named))
    if len(periods) > MAX_PERIODS:
        raise NotUnderstoodError([])

    periods = periods or (_ALL_DATA,)
    target_range = _target_range(limits)
    asked = read_values(
        "".join(marked), period_count=len(periods), all_data=periods == (_ALL_DATA,)
    )
    if isinstance(asked, Unclear):
        raise UnclearValuesError(asked)

    return QuestionScope(periods, target_range, asked)


def _mark_limits(limits: dict[str, Decimal]) -> str:
    if len(limits) == 2:
        return BETWEEN_MARK
    return ABOVE_MARK if "upper_bound" in limits else BELOW_MARK


def _normalise(question: str) -> str:
    text = unicodedata.normalize("NFC", question)
    text = re.sub("[‐‑‒–—−]", "-", text).replace("’", "'")
    text = text.replace("ё", "е").replace("Ё", "Е")
    return re.sub(r"\s+", " ", text)


def _match_period(text: str, position: int) -> tuple[Period, int] | None:
    for pattern, read in PERIODS:
        if match := pattern.match(text, position):
            try:
                period = _PERIOD_ADAPTER.validate_python(read(match))
            except (PhraseError, ValidationError):
                raise NotUnderstoodError([match[0]]) from None
            return period, match.end()

    return None


def _match_known(text: str, position: int) -> re.Match[str] | None:
    for pattern in PHRASES:
        if match := pattern.match(text, position):
            return match

    match = _WORD.match(text, position)
    if match is None:
        return None

    # A full stop, a colon or a dash can follow the word.
    word = match[0].rstrip(".:'-").lower()
    return match if word in WORDS else None


def _check_together(named: list[_NamedPeriod]) -> None:
    """Refuse periods that could mean something else together."""
    if named and named[0].is_compared:
        raise NotUnderstoodError([])

    for first, second in pairwise(named):
        # "Last week of last month" is neither of them.
        between = set(re.findall(r"\w+", second.before.lower()))
        listed = second.before.strip() == "," and type(first.period) is type(
            second.period
        )
        if not (listed or between & CONNECTORS or second.is_compared):
            raise NotUnderstoodError([])

    # The month before in "November and the previous month" is October, whatever month
    # it is now. Only next to "this month" it is the one before now.
    for name in named:
        kind = name.period.period
        others = {other.period.period for other in named if other is not name}
        if _PREVIOUS.search(name.text) and (
            kind in others or not others <= {kind.replace("previous", "this")}
        ):
            raise NotUnderstoodError([])

    # In "October and November 2025" the year can be meant for both.
    periods = [name.period for name in named]
    with_year = {
        period.year is not None
        for period in periods
        if isinstance(period, Month | Dates)
    }
    # So can the month in "November 2024 and 2025".
    bare_year = any(
        isinstance(name.period, WholeYear) and name.text[0].isdigit() for name in named
    )
    if len(with_year) > 1 or (
        bare_year and not all(isinstance(period, WholeYear) for period in periods)
    ):
        raise NotUnderstoodError([])


def _target_range(limits: dict[str, set[Decimal]]) -> TargetRange:
    if any(len(values) > 1 for values in limits.values()):
        raise NotUnderstoodError([])

    target_range = TargetRange(
        **{name: value for name, values in limits.items() for value in values}
    )
    if not 0 < target_range.lower_bound < target_range.upper_bound:
        raise LimitsError("Limits not in order")

    return target_range
