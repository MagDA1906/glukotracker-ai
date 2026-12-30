"""Synthetic measurements, and what is right to say about them.

Calculated here on its own, so that a mistake of the application is not repeated.
"""

import math
import random
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from zoneinfo import ZoneInfo

# The same for every question. The model is not told either of them.
TIMEZONE = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 17, 14, 20, tzinfo=TIMEZONE).astimezone(UTC)

# How long a measurement is valid for, and the Coverage that has to be mentioned.
VALID_FOR = timedelta(minutes=15)
LOW_COVERAGE = 70

_FIRST_DAY = date(2025, 10, 1)
_SEED = 10
_TENTH = Decimal("0.1")

Measurement = tuple[datetime, Decimal]


@dataclass(frozen=True)
class Period:
    """The moments from start, included, to end, excluded."""

    start: datetime
    end: datetime
    unfinished: bool = False


@dataclass(frozen=True)
class Expected:
    """What is true for one period, rounded as in an answer."""

    count: int
    average: Decimal | None
    minimum: Decimal | None
    maximum: Decimal | None
    coverage: Decimal

    @property
    def low_coverage(self) -> bool:
        return self.coverage < LOW_COVERAGE


@cache
def measurements(dataset: str) -> tuple[Measurement, ...]:
    """regular: every 15 minutes. gaps: only from 8 to 16 o'clock. empty: none."""
    match dataset:
        case "regular":
            return tuple(_measure())
        case "gaps":
            return tuple(
                (at, value)
                for at, value in _measure()
                if 8 <= at.astimezone(TIMEZONE).hour < 16
            )
        case "empty":
            return ()
    raise ValueError(f"There is no dataset {dataset!r}.")


def _measure() -> list[Measurement]:
    # Not for secrets: the same numbers are needed in every run.
    numbers = random.Random(_SEED)
    first = datetime.combine(_FIRST_DAY, datetime.min.time(), TIMEZONE).astimezone(UTC)
    days = (NOW - first) / timedelta(days=1)
    result = []
    level = 0.0
    day = None
    at = first
    while at < NOW:
        local = at.astimezone(TIMEZONE)
        if local.date() != day:
            day = local.date()
            # It falls in the long run, and the seed is chosen, so that every period
            # of the questions has another average.
            trend = 11.5 - 5 * ((at - first) / timedelta(days=1)) / days
            level = trend + 5 * numbers.random() - 2.5
        hour = local.hour + local.minute / 60
        value = level + 2 * math.sin(hour * math.pi / 6) + 2 * numbers.random() - 1
        result.append((at, Decimal(str(round(min(max(value, 2.1), 21), 1)))))
        at += VALID_FOR
    return result


def expect(dataset: str, period: Period) -> Expected:
    rows = measurements(dataset)
    first = bisect_left(rows, (period.start,))
    last = bisect_left(rows, (period.end,))
    values = [value for _, value in rows[first:last]]

    covered = timedelta()
    # The one before the period can hold into it.
    for index in range(max(first - 1, 0), last):
        at = rows[index][0]
        until = min(at + VALID_FOR, period.end)
        if index + 1 < len(rows):
            until = min(until, rows[index + 1][0])
        covered += max(until - max(at, period.start), timedelta())

    return Expected(
        count=len(values),
        average=_round(sum(values, Decimal()) / len(values)) if values else None,
        minimum=min(values, default=None),
        maximum=max(values, default=None),
        coverage=_round(
            Decimal(covered // timedelta(seconds=1) * 100)
            / Decimal((period.end - period.start) // timedelta(seconds=1))
        ),
    )


def _round(value: Decimal) -> Decimal:
    return value.quantize(_TENTH, rounding=ROUND_HALF_UP)
