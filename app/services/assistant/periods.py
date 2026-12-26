"""The periods the model may name. Only the backend computes their bounds."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from app.services.analytics.data_range import DataRange
from app.services.analytics.time_in_range import DEFAULT_MAX_GAP


class _Period(BaseModel):
    # Values from the model are not converted or guessed.
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class AllData(_Period):
    period: Literal["all_data"]


class LastDays(_Period):
    period: Literal["last_days"]
    n: PositiveInt


class LastHours(_Period):
    period: Literal["last_hours"]
    n: PositiveInt


Period = Annotated[AllData | LastDays | LastHours, Field(discriminator="period")]

# What the model is told about the periods above.
PERIOD_EXAMPLES = (
    '{"period": "all_data"} for all data,'
    ' {"period": "last_days", "n": 7} for the last 7 days,'
    ' {"period": "last_hours", "n": 24} for the last 24 hours'
)

# JSON Schema. Flat, because the model does not fill in nested objects reliably.
PERIOD_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "period": {
            "type": "string",
            "enum": ["all_data", "last_days", "last_hours"],
            "description": (
                "last_days and last_hours are counted back from the current"
                " time, not in calendar days."
            ),
        },
        "n": {
            "type": "integer",
            "minimum": 1,
            "description": (
                "Number of days or hours. Required for last_days and"
                " last_hours, omitted for all_data."
            ),
        },
    },
    "required": ["period"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Interval:
    """The moments from start, included, to end, excluded."""

    start: datetime
    end: datetime


class PeriodError(ValueError):
    """The period has no bounds. The message explains it to the model."""


def compute_interval(
    period: Period, *, now: datetime, data_range: DataRange
) -> Interval | None:
    """Return None for all data if there is none before now."""
    match period:
        case AllData():
            return _compute_all_data(now=now, data_range=data_range)
        case LastDays(n=n):
            return _compute_last(n, timedelta(days=1), now=now)
        case LastHours(n=n):
            return _compute_last(n, timedelta(hours=1), now=now)


def _compute_all_data(*, now: datetime, data_range: DataRange) -> Interval | None:
    first, last = data_range.first_measurement_at, data_range.last_measurement_at
    if first is None or last is None or first >= now:
        return None

    # Compared before adding, because the last moment of the calendar has no later one.
    end = now if last >= now - DEFAULT_MAX_GAP else last + DEFAULT_MAX_GAP

    return Interval(first, end)


def _compute_last(n: int, unit: timedelta, *, now: datetime) -> Interval:
    try:
        return Interval(now - n * unit, now)
    except OverflowError:
        raise PeriodError("n is too large.") from None
