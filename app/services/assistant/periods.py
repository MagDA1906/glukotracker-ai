"""The periods a question can be about, and their bounds."""

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import MAXYEAR, MINYEAR, UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from app.services.analytics.data_range import DataRange
from app.services.analytics.time_in_range import DEFAULT_MAX_GAP

DAY = timedelta(days=1)
END_OF_NIGHT = time(6)

MonthNumber = Annotated[int, Field(ge=1, le=12)]
# MM-DD. Whether the day exists is checked later, because it depends on the year.
MONTH_DAY_PATTERN = "^[0-9]{2}-[0-9]{2}$"
MonthDay = Annotated[str, Field(pattern=MONTH_DAY_PATTERN)]
Year = Annotated[int, Field(ge=MINYEAR, le=MAXYEAR)]


class _Period(BaseModel):
    # Nothing is converted or guessed.
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class AllData(_Period):
    kind: Literal["all_data"]


class LastDays(_Period):
    kind: Literal["last_days"]
    n: PositiveInt


class LastHours(_Period):
    kind: Literal["last_hours"]
    n: PositiveInt


class LastWeeks(_Period):
    kind: Literal["last_weeks"]
    n: PositiveInt


class LastMonths(_Period):
    kind: Literal["last_months"]
    n: PositiveInt


class CurrentOrPrevious(_Period):
    kind: Literal[
        "today",
        "yesterday",
        "this_week",
        "previous_week",
        "this_month",
        "previous_month",
        "this_year",
        "previous_year",
    ]


class Month(_Period):
    kind: Literal["month"]
    month: MonthNumber
    year: Year | None = None


class WholeYear(_Period):
    kind: Literal["year"]
    year: Year


class Dates(_Period):
    kind: Literal["dates"]
    start: MonthDay
    # Included in the period.
    end: MonthDay
    # Of the start. An end before the start is in the next year.
    year: Year | None = None


class Night(_Period):
    """From midnight to 6 o'clock of one day."""

    kind: Literal["night"]
    # Today if left out.
    day: MonthDay | None = None
    year: Year | None = None


Period = Annotated[
    AllData
    | LastHours
    | LastDays
    | LastWeeks
    | LastMonths
    | CurrentOrPrevious
    | Month
    | WholeYear
    | Dates
    | Night,
    Field(discriminator="kind"),
]


@dataclass(frozen=True)
class Interval:
    """The moments from start, included, to end, excluded."""

    start: datetime
    end: datetime
    # Whether a period of the calendar was cut at now. end alone does not tell it: at
    # midnight yesterday ends now too. The same bounds are still the same interval.
    unfinished: bool = field(default=False, compare=False)


class PeriodError(ValueError):
    """The period has no bounds."""


def compute_interval(
    period: Period, *, now: datetime, timezone: ZoneInfo, data_range: DataRange
) -> Interval | None:
    """Return None for all data if there is none before now."""
    today = now.astimezone(timezone).date()
    end_time = None

    match period:
        case AllData():
            return _compute_all_data(now=now, data_range=data_range)
        case LastDays(n=n):
            return _compute_last(n, DAY, now=now)
        case LastHours(n=n):
            return _compute_last(n, timedelta(hours=1), now=now)
        case LastWeeks(n=n):
            return _compute_last(n, 7 * DAY, now=now)
        case LastMonths(n=n):
            return _compute_last_months(n, now=now, timezone=timezone)
        case CurrentOrPrevious():
            first, last = _days_of_current_or_previous(period, today)
        case Month(month=month, year=year):
            first = date(year or _latest_year(month, 1, today), month, 1)
            last = _last_of_month(first)
        case WholeYear(year=year):
            first, last = _days_of_year(year)
        case Dates():
            first, last = _days_of_dates(period, today)
        case Night():
            first = last = _day_of_night(period, today)
            end_time = END_OF_NIGHT

    if first > today:
        raise PeriodError("The period is entirely in the future.")

    end = (
        _start_of(last + DAY, timezone)
        if end_time is None
        else _to_moment(last, end_time, timezone)
    )
    return Interval(_start_of(first, timezone), min(end, now), unfinished=end > now)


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


def _compute_last_months(n: int, *, now: datetime, timezone: ZoneInfo) -> Interval:
    """Begin on the same day and time n months ago, or on the last day there was."""
    local = now.astimezone(timezone)
    year, month_index = divmod(local.year * 12 + local.month - 1 - n, 12)
    if year < MINYEAR:
        raise PeriodError("n is too large.")

    month = month_index + 1
    day = min(local.day, monthrange(year, month)[1])
    try:
        start = local.replace(year=year, month=month, day=day).astimezone(UTC)
    except OverflowError:
        raise PeriodError("n is too large.") from None

    return Interval(start, now)


def _days_of_current_or_previous(
    period: CurrentOrPrevious, today: date
) -> tuple[date, date]:
    """Return the first and the last day."""
    monday = today - today.weekday() * DAY
    first_of_month = today.replace(day=1)

    match period.kind:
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
        case "this_year":
            return _days_of_year(today.year)
        case "previous_year":
            return _days_of_year(today.year - 1)


def _days_of_year(year: int) -> tuple[date, date]:
    """Return the first and the last day."""
    return date(year, 1, 1), date(year, 12, 31)


def _days_of_dates(period: Dates, today: date) -> tuple[date, date]:
    """Return the first and the last day."""
    start, end = _parse_month_day(period.start), _parse_month_day(period.end)
    year = period.year or _latest_year(*start, today)
    end_year = year + 1 if end < start else year

    return _to_date(year, *start), _to_date(end_year, *end)


def _day_of_night(period: Night, today: date) -> date:
    if period.day is None:
        return today

    day = _parse_month_day(period.day)
    return _to_date(period.year or _latest_year(*day, today), *day)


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
    return _to_moment(day, time(), timezone)


def _to_moment(day: date, at: time, timezone: ZoneInfo) -> datetime:
    try:
        return datetime.combine(day, at, timezone).astimezone(UTC)
    except OverflowError:
        raise PeriodError("The period begins before the year 1.") from None
