"""Finds the names of periods in a question or in an answer."""

from pydantic import TypeAdapter, ValidationError

from app.services.assistant.periods import (
    AllData,
    LastDays,
    LastHours,
    LastWeeks,
    Month,
    Night,
    Period,
)
from app.services.assistant.vocabulary import PERIODS, PhraseError
from app.services.assistant.wordings import (
    ALL_DATA,
    RUSSIAN_CALENDAR,
    RUSSIAN_MONTHS,
    UNIT_NAMES,
)

_PERIOD_ADAPTER: TypeAdapter[Period] = TypeAdapter(Period)


def match_asked_period(text: str, position: int) -> tuple[Period | None, int] | None:
    """Return the period named there and its end.

    Without a period, the words name one that does not exist, such as 31 February.
    """
    for pattern, read in PERIODS:
        if match := pattern.match(text, position):
            try:
                return _PERIOD_ADAPTER.validate_python(read(match)), match.end()
            except (PhraseError, ValidationError):
                return None, match.end()

    return None


def match_named_period(text: str, position: int) -> tuple[Period | None, int] | None:
    """Also find the wordings that only an answer has."""
    if match := RUSSIAN_CALENDAR.match(text, position):
        which = "this" if match["which"].lower() in ("эт", "текущ") else "previous"
        name = f"{which}_{UNIT_NAMES[match['unit'].lower()]}"
        return _PERIOD_ADAPTER.validate_python({"kind": name}), match.end()

    if match := ALL_DATA.match(text, position):
        return AllData(kind="all_data"), match.end()

    if found := match_asked_period(text, position):
        return found

    for month, pattern in enumerate(RUSSIAN_MONTHS, start=1):
        if match := pattern.match(text, position):
            return Month(kind="month", month=month), match.end()

    return None


def is_same(named: Period, asked: Period) -> bool:
    """Tell whether the name fits the period. It can leave out the year."""
    if isinstance(named, Month) and isinstance(asked, Month):
        return named.month == asked.month and named.year in (None, asked.year)
    if isinstance(named, Night) and isinstance(asked, Night):
        # "Last night" is not the night of 5 November.
        return named.day == asked.day and named.year in (None, asked.year)
    if (hours := _hours_of(named)) is not None:
        return hours == _hours_of(asked)
    return named == asked


def _hours_of(period: Period) -> int | None:
    """The last week and the last 7 days are the same."""
    match period:
        case LastHours(n=n):
            return n
        case LastDays(n=n):
            return n * 24
        case LastWeeks(n=n):
            return n * 7 * 24
        case _:
            return None
