"""The periods the model may name. Only the backend computes their bounds."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import MAXYEAR, MINYEAR, UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from app.services.analytics.data_range import DataRange
from app.services.analytics.time_in_range import DEFAULT_MAX_GAP

DAY = timedelta(days=1)

MonthNumber = Annotated[int, Field(ge=1, le=12)]
# MM-DD. Whether the day exists is checked later, because it depends on the year.
MONTH_DAY_PATTERN = "^[0-9]{2}-[0-9]{2}$"
MonthDay = Annotated[str, Field(pattern=MONTH_DAY_PATTERN)]
Year = Annotated[int, Field(ge=MINYEAR, le=MAXYEAR)]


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


class CurrentOrPrevious(_Period):
    period: Literal[
        "today",
        "yesterday",
        "this_week",
        "previous_week",
        "this_month",
        "previous_month",
    ]


class Month(_Period):
    period: Literal["month"]
    month: MonthNumber
    year: Year | None = None


class Dates(_Period):
    period: Literal["dates"]
    start: MonthDay
    # Included in the period.
    end: MonthDay
    # Of the start. An end before the start is in the next year.
    year: Year | None = None


Period = Annotated[
    AllData | LastDays | LastHours | CurrentOrPrevious | Month | Dates,
    Field(discriminator="period"),
]

# What the model is told about the periods above.
PERIOD_EXAMPLES = (
    '{"period": "all_data"} for all data,'
    ' {"period": "last_days", "n": 7} for the last 7 days,'
    ' {"period": "last_hours", "n": 24} for the last 24 hours,'
    ' {"period": "previous_week"} for the last calendar week,'
    ' {"period": "month", "month": 11} for November,'
    ' {"period": "dates", "start": "11-05", "end": "11-12"} for 5 to 12 November'
)

# JSON Schema. Flat, because the model does not fill in nested objects reliably.
PERIOD_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "period": {
            "type": "string",
            "enum": [
                "all_data",
                "last_days",
                "last_hours",
                "today",
                "yesterday",
                "this_week",
                "previous_week",
                "this_month",
                "previous_month",
                "month",
                "dates",
            ],
            "description": (
                "Only the name of the kind. n, month, start, end and year are"
                " separate arguments next to it."
                " last_days and last_hours are counted back from the current"
                " time, not in calendar days. The others follow the calendar;"
                " weeks begin on Monday. dates is one day or any range of days."
            ),
        },
        "n": {
            "type": "integer",
            "minimum": 1,
            "description": (
                "Number of days or hours. Required for last_days and"
                " last_hours, omitted for the others."
            ),
        },
        "month": {
            "type": "integer",
            "minimum": 1,
            "maximum": 12,
            "description": "Required for month, omitted for the others.",
        },
        "start": {
            "type": "string",
            "pattern": MONTH_DAY_PATTERN,
            "description": (
                "First day as MM-DD. Required for dates, omitted for the others."
            ),
        },
        "end": {
            "type": "string",
            "pattern": MONTH_DAY_PATTERN,
            "description": (
                "Last day as MM-DD, included in the period. Required for dates,"
                " omitted for the others."
            ),
        },
        "year": {
            "type": "integer",
            "description": (
                "Year of month, or of the start of dates. Omit it unless the"
                " question names a year: the latest one is used."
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
    period: Period, *, now: datetime, timezone: ZoneInfo, data_range: DataRange
) -> Interval | None:
    """Return None for all data if there is none before now."""
    today = now.astimezone(timezone).date()

    match period:
        case AllData():
            return _compute_all_data(now=now, data_range=data_range)
        case LastDays(n=n):
            return _compute_last(n, DAY, now=now)
        case LastHours(n=n):
            return _compute_last(n, timedelta(hours=1), now=now)
        case CurrentOrPrevious():
            first, last = _days_of_current_or_previous(period, today)
        case Month(month=month, year=year):
            first = date(year or _latest_year(month, 1, today), month, 1)
            last = _last_of_month(first)
        case Dates():
            first, last = _days_of_dates(period, today)

    if first > today:
        raise PeriodError(
            "The period is entirely in the future."
            " Omit the year unless the question names it."
        )

    return Interval(
        _start_of(first, timezone), min(_start_of(last + DAY, timezone), now)
    )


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


def _days_of_current_or_previous(
    period: CurrentOrPrevious, today: date
) -> tuple[date, date]:
    """Return the first and the last day."""
    monday = today - today.weekday() * DAY
    first_of_month = today.replace(day=1)

    match period.period:
        case "today":
            return today, today
        case "yesterday":
            return today - DAY, today - DAY
        case "this_week":
            return monday, monday + 6 * DAY
        case "previous_week":
            return monday - 7 * DAY, monday - DAY
        case "this_month":
            return first_of_month, _last_of_month(today)
        case "previous_month":
            last = first_of_month - DAY
            return last.replace(day=1), last


def _days_of_dates(period: Dates, today: date) -> tuple[date, date]:
    """Return the first and the last day."""
    start, end = _parse_month_day(period.start), _parse_month_day(period.end)
    year = period.year or _latest_year(*start, today)
    end_year = year + 1 if end < start else year

    return _to_date(year, *start), _to_date(end_year, *end)


def _parse_month_day(value: str) -> tuple[int, int]:
    month, day = value.split("-")
    return int(month), int(day)


def _to_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise PeriodError(f"{year}-{month:02}-{day:02} does not exist.") from None


def _latest_year(month: int, day: int, today: date) -> int:
    """Return the latest year in which this day is not after today."""
    return today.year if (month, day) <= (today.month, today.day) else today.year - 1


def _last_of_month(day: date) -> date:
    return day.replace(day=monthrange(day.year, day.month)[1])


def _start_of(day: date, timezone: ZoneInfo) -> datetime:
    # If clocks skip midnight, this is the moment they are changed.
    try:
        return datetime.combine(day, time(), timezone).astimezone(UTC)
    except OverflowError:
        raise PeriodError("The period begins before the year 1.") from None
