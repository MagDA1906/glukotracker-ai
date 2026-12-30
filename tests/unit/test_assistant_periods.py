from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import TypeAdapter

from app.services.analytics.data_range import DataRange
from app.services.assistant.periods import (
    AllData,
    Interval,
    LastDays,
    LastHours,
    LastWeeks,
    Period,
    PeriodError,
    compute_interval,
)

NOW = datetime(2026, 12, 26, 10, 30, 15, 123456, tzinfo=UTC)
EMPTY = DataRange(None, None, 0)


def compute(
    period: Period, now: datetime, timezone: str = "UTC", data: DataRange = EMPTY
) -> Interval | None:
    return compute_interval(
        period, now=now, timezone=ZoneInfo(timezone), data_range=data
    )


def data_range(first: datetime, last: datetime) -> DataRange:
    return DataRange(first, last, 2)


@pytest.mark.parametrize(
    ("period", "start"),
    [
        (
            LastDays(kind="last_days", n=1),
            datetime(2026, 12, 25, 10, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastDays(kind="last_days", n=30),
            datetime(2026, 11, 26, 10, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastHours(kind="last_hours", n=1),
            datetime(2026, 12, 26, 9, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastHours(kind="last_hours", n=36),
            datetime(2026, 12, 24, 22, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastWeeks(kind="last_weeks", n=2),
            datetime(2026, 12, 12, 10, 30, 15, 123456, tzinfo=UTC),
        ),
    ],
    ids=str,
)
def test_last_hours_days_and_weeks_are_exact_durations_until_now(
    period: Period, start: datetime
):
    # The data does not matter: the period can be outside of it.
    assert compute(period, NOW) == Interval(start, NOW)


@pytest.mark.parametrize("period", ["last_days", "last_weeks", "last_months"])
@pytest.mark.parametrize("n", [10**6, 10**30])
def test_period_before_the_calendar_is_an_error(period: str, n: int):
    with pytest.raises(PeriodError, match="n is too large"):
        compute(PERIOD.validate_python({"kind": period, "n": n}), NOW)


FIRST = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("last", "end"),
    [
        (
            datetime(2026, 12, 5, 21, 15, tzinfo=UTC),
            datetime(2026, 12, 5, 21, 30, tzinfo=UTC),
        ),
        (datetime(2026, 12, 26, 10, 20, tzinfo=UTC), NOW),
        # Later than now, and too late to add 15 minutes to it.
        (datetime(9999, 12, 31, 23, 59, tzinfo=UTC), NOW),
        (FIRST, datetime(2026, 11, 1, 6, 45, tzinfo=UTC)),
    ],
    ids=["past", "less than 15 minutes ago", "future", "one measurement"],
)
def test_all_data_ends_15_minutes_after_the_last_measurement_or_now(
    last: datetime, end: datetime
):
    interval = compute(AllData(kind="all_data"), NOW, data=data_range(FIRST, last))

    assert interval == Interval(FIRST, end)


@pytest.mark.parametrize(
    "data",
    [
        EMPTY,
        data_range(NOW, NOW),
        data_range(datetime(2027, 1, 1, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)),
    ],
    ids=["empty", "starts now", "starts in the future"],
)
def test_all_data_without_data_before_now_has_no_interval(data: DataRange):
    assert compute(AllData(kind="all_data"), NOW, data=data) is None


PERIOD: TypeAdapter[Period] = TypeAdapter(Period)


def compute_calendar(
    now: str, timezone: str, period: str, **arguments: Any
) -> tuple[str, str]:
    """Take now and give the bounds in UTC, written as 2026-12-26 10:30."""
    interval = compute(
        PERIOD.validate_python({"kind": period, **arguments}),
        datetime.fromisoformat(now).replace(tzinfo=UTC),
        timezone,
    )
    assert interval is not None
    assert interval.start.tzinfo is interval.end.tzinfo is UTC
    return f"{interval.start:%Y-%m-%d %H:%M}", f"{interval.end:%Y-%m-%d %H:%M}"


@pytest.mark.parametrize(
    ("now", "timezone", "period", "start", "end"),
    [
        # Saturday, 11:30 in Berlin.
        ("2026-12-26 10:30", "Europe/Berlin", "today", "2026-12-25 23:00", None),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            "yesterday",
            "2026-12-24 23:00",
            "2026-12-25 23:00",
        ),
        ("2026-12-26 10:30", "Europe/Berlin", "this_week", "2026-12-20 23:00", None),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            "previous_week",
            "2026-12-13 23:00",
            "2026-12-20 23:00",
        ),
        ("2026-12-26 10:30", "Europe/Berlin", "this_month", "2026-11-30 23:00", None),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            "previous_month",
            "2026-10-31 23:00",
            "2026-11-30 23:00",
        ),
        # Already Friday, 1 January 2027 in Tokyo.
        ("2026-12-31 16:00", "Asia/Tokyo", "today", "2026-12-31 15:00", None),
        (
            "2026-12-31 16:00",
            "Asia/Tokyo",
            "yesterday",
            "2026-12-30 15:00",
            "2026-12-31 15:00",
        ),
        ("2026-12-31 16:00", "Asia/Tokyo", "this_week", "2026-12-27 15:00", None),
        ("2026-12-31 16:00", "Asia/Tokyo", "this_month", "2026-12-31 15:00", None),
        (
            "2026-12-31 16:00",
            "Asia/Tokyo",
            "previous_month",
            "2026-11-30 15:00",
            "2026-12-31 15:00",
        ),
        # Still Sunday, 1 March 2026 in New York.
        (
            "2026-03-02 04:59",
            "America/New_York",
            "this_week",
            "2026-02-23 05:00",
            None,
        ),
        (
            "2026-03-02 04:59",
            "America/New_York",
            "previous_month",
            "2026-02-01 05:00",
            "2026-03-01 05:00",
        ),
        # A minute later it is Monday.
        ("2026-03-02 05:00", "America/New_York", "this_week", "2026-03-02 05:00", None),
        (
            "2026-03-02 05:00",
            "America/New_York",
            "previous_week",
            "2026-02-23 05:00",
            "2026-03-02 05:00",
        ),
        # Clocks went forward on 29 March 2026: that day had 23 hours.
        (
            "2026-03-30 08:00",
            "Europe/Berlin",
            "yesterday",
            "2026-03-28 23:00",
            "2026-03-29 22:00",
        ),
        (
            "2026-03-30 08:00",
            "Europe/Berlin",
            "previous_week",
            "2026-03-22 23:00",
            "2026-03-29 22:00",
        ),
        ("2026-03-31 08:00", "Europe/Berlin", "this_month", "2026-02-28 23:00", None),
        # Clocks went back on 25 October 2026: that day had 25 hours.
        (
            "2026-10-26 08:00",
            "Europe/Berlin",
            "yesterday",
            "2026-10-24 22:00",
            "2026-10-25 23:00",
        ),
        (
            "2026-11-02 08:00",
            "Europe/Berlin",
            "previous_month",
            "2026-09-30 22:00",
            "2026-10-31 23:00",
        ),
        # In Santiago clocks went forward at midnight, so the day began at 01:00.
        ("2026-09-06 12:00", "America/Santiago", "today", "2026-09-06 04:00", None),
        ("2026-12-26 10:30", "Europe/Berlin", "this_year", "2025-12-31 23:00", None),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            "previous_year",
            "2024-12-31 23:00",
            "2025-12-31 23:00",
        ),
        # 2027 has begun in Tokyo, but not yet in New York.
        ("2026-12-31 16:00", "Asia/Tokyo", "this_year", "2026-12-31 15:00", None),
        (
            "2026-12-31 16:00",
            "America/New_York",
            "previous_year",
            "2025-01-01 05:00",
            "2026-01-01 05:00",
        ),
        # 29 February of a leap year.
        (
            "2028-03-01 12:00",
            "UTC",
            "yesterday",
            "2028-02-29 00:00",
            "2028-03-01 00:00",
        ),
    ],
)
def test_calendar_periods_follow_the_time_zone_and_end_no_later_than_now(
    now: str, timezone: str, period: str, start: str, end: str | None
):
    # An end that is not given is now.
    assert compute_calendar(now, timezone, period) == (start, end or now)


@pytest.mark.parametrize(
    ("now", "timezone", "month", "start", "end"),
    [
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            11,
            "2026-10-31 23:00",
            "2026-11-30 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            1,
            "2025-12-31 23:00",
            "2026-01-31 23:00",
        ),
        # The current month has not finished.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            12,
            "2026-11-30 23:00",
            "2026-12-26 10:30",
        ),
        # In January, December is the one of the previous year.
        (
            "2027-01-05 10:30",
            "Europe/Berlin",
            12,
            "2026-11-30 23:00",
            "2026-12-31 23:00",
        ),
        # December has begun in Tokyo, but not yet in UTC.
        (
            "2026-11-30 16:00",
            "Asia/Tokyo",
            12,
            "2026-11-30 15:00",
            "2026-11-30 16:00",
        ),
        (
            "2026-11-30 16:00",
            "UTC",
            12,
            "2025-12-01 00:00",
            "2026-01-01 00:00",
        ),
        # Both clock changes of 2026.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            3,
            "2026-02-28 23:00",
            "2026-03-31 22:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            10,
            "2026-09-30 22:00",
            "2026-10-31 23:00",
        ),
        # February of a leap year.
        (
            "2028-12-26 10:30",
            "UTC",
            2,
            "2028-02-01 00:00",
            "2028-03-01 00:00",
        ),
    ],
)
def test_month_without_a_year_is_the_latest_that_has_begun(
    now: str, timezone: str, month: int, start: str, end: str
):
    assert compute_calendar(now, timezone, "month", month=month) == (start, end)


@pytest.mark.parametrize(
    ("now", "timezone", "n", "start"),
    [
        ("2026-12-26 10:30", "UTC", 1, "2026-11-26 10:30"),
        ("2027-01-05 15:00", "America/New_York", 3, "2026-10-05 14:00"),
        ("2026-12-26 10:30", "UTC", 24, "2024-12-26 10:30"),
        # The day does not exist in the earlier month, so it is the last one there.
        ("2026-05-31 10:30", "UTC", 3, "2026-02-28 10:30"),
        ("2028-03-31 10:30", "UTC", 1, "2028-02-29 10:30"),
        # The same time of day in Berlin, although clocks went back in October.
        ("2026-12-15 09:30", "Europe/Berlin", 2, "2026-10-15 08:30"),
        # 02:30 did not exist in Berlin on 29 March: clocks went from 02:00 to 03:00.
        ("2026-04-29 00:30", "Europe/Berlin", 1, "2026-03-29 01:30"),
        # The first day of a month in Tokyo, the last one of the month before in UTC.
        ("2026-11-30 16:00", "Asia/Tokyo", 1, "2026-10-31 16:00"),
    ],
)
def test_last_months_begin_on_the_same_day_and_time_of_an_earlier_month(
    now: str, timezone: str, n: int, start: str
):
    assert compute_calendar(now, timezone, "last_months", n=n) == (start, now)


@pytest.mark.parametrize(
    ("now", "timezone", "year", "start", "end"),
    [
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            2025,
            "2024-12-31 23:00",
            "2025-12-31 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            2026,
            "2025-12-31 23:00",
            "2026-12-26 10:30",
        ),
    ],
)
def test_named_year(now: str, timezone: str, year: int, start: str, end: str):
    assert compute_calendar(now, timezone, "year", year=year) == (start, end)


def test_month_with_a_year_is_not_replaced_by_a_later_one():
    bounds = compute_calendar(
        "2026-12-26 10:30", "Europe/Berlin", "month", month=11, year=2024
    )

    assert bounds == ("2024-10-31 23:00", "2024-11-30 23:00")


@pytest.mark.parametrize(
    ("now", "timezone", "arguments", "start", "end"),
    [
        # The end day is included.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "11-05", "end": "11-12"},
            "2026-11-04 23:00",
            "2026-11-12 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-03", "end": "12-03"},
            "2026-12-02 23:00",
            "2026-12-03 23:00",
        ),
        # Not finished yet: the end day is today, or later.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-26", "end": "12-26"},
            "2026-12-25 23:00",
            "2026-12-26 10:30",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-20", "end": "12-31"},
            "2026-12-19 23:00",
            "2026-12-26 10:30",
        ),
        # Tomorrow has not begun, so it is the one of the previous year.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-27", "end": "12-28"},
            "2025-12-26 23:00",
            "2025-12-28 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "11-05", "end": "11-12", "year": 2025},
            "2025-11-04 23:00",
            "2025-11-12 23:00",
        ),
        # Across the year. The year that is named or chosen is that of the start.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-20", "end": "01-10"},
            "2026-12-19 23:00",
            "2026-12-26 10:30",
        ),
        (
            "2027-01-20 10:30",
            "Europe/Berlin",
            {"start": "12-20", "end": "01-10"},
            "2026-12-19 23:00",
            "2027-01-10 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-20", "end": "01-10", "year": 2024},
            "2024-12-19 23:00",
            "2025-01-10 23:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "12-31", "end": "12-30", "year": 2024},
            "2024-12-30 23:00",
            "2025-12-30 23:00",
        ),
        # Both clock changes of 2026, on 29 March and 25 October.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "03-29", "end": "03-29"},
            "2026-03-28 23:00",
            "2026-03-29 22:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"start": "10-25", "end": "10-25"},
            "2026-10-24 22:00",
            "2026-10-25 23:00",
        ),
        # 29 February in the leap year 2028: on that day, and until it comes again.
        (
            "2028-02-29 12:00",
            "UTC",
            {"start": "02-29", "end": "02-29"},
            "2028-02-29 00:00",
            "2028-02-29 12:00",
        ),
        (
            "2029-02-28 12:00",
            "UTC",
            {"start": "02-29", "end": "02-29"},
            "2028-02-29 00:00",
            "2028-03-01 00:00",
        ),
        # The end is in the leap year, although the start is not.
        (
            "2028-06-01 12:00",
            "UTC",
            {"start": "12-01", "end": "02-29"},
            "2027-12-01 00:00",
            "2028-03-01 00:00",
        ),
    ],
)
def test_dates_run_from_the_start_day_to_the_end_of_the_end_day_or_now(
    now: str, timezone: str, arguments: dict[str, Any], start: str, end: str
):
    assert compute_calendar(now, timezone, "dates", **arguments) == (start, end)


@pytest.mark.parametrize(
    ("now", "arguments", "missing"),
    [
        ("2026-12-26 10:30", {"start": "02-29", "end": "03-05"}, "2026-02-29"),
        # The year is chosen first: 2028 has this day, but it is not looked for.
        ("2029-03-01 10:30", {"start": "02-29", "end": "02-29"}, "2029-02-29"),
        ("2028-02-28 10:30", {"start": "02-29", "end": "02-29"}, "2027-02-29"),
        (
            "2026-12-26 10:30",
            {"start": "02-29", "end": "02-29", "year": 2025},
            "2025-02-29",
        ),
        # The end is in the next year.
        ("2026-12-26 10:30", {"start": "12-01", "end": "02-29"}, "2027-02-29"),
        ("2028-12-26 10:30", {"start": "02-30", "end": "03-02"}, "2028-02-30"),
        ("2026-12-26 10:30", {"start": "11-01", "end": "11-31"}, "2026-11-31"),
        ("2026-12-26 10:30", {"start": "00-10", "end": "01-10"}, "2026-00-10"),
        ("2026-12-26 10:30", {"start": "12-01", "end": "12-00"}, "2027-12-00"),
        ("2026-12-26 10:30", {"start": "13-01", "end": "13-02"}, "2025-13-01"),
        (
            "2026-12-26 10:30",
            {"start": "12-20", "end": "01-10", "year": 9999},
            "10000-01-10",
        ),
    ],
)
def test_date_that_does_not_exist_is_an_error(
    now: str, arguments: dict[str, Any], missing: str
):
    with pytest.raises(PeriodError, match=f"{missing} does not exist"):
        compute_calendar(now, "UTC", "dates", **arguments)


@pytest.mark.parametrize(
    ("now", "timezone", "period", "arguments"),
    [
        ("2026-12-26 10:30", "UTC", "month", {"month": 1, "year": 2027}),
        ("2026-12-26 10:30", "UTC", "month", {"month": 12, "year": 9999}),
        (
            "2026-12-26 10:30",
            "UTC",
            "dates",
            {"start": "12-27", "end": "12-28", "year": 2026},
        ),
        ("2026-12-26 10:30", "UTC", "year", {"year": 2027}),
        ("2026-12-26 10:30", "UTC", "year", {"year": 9999}),
        # January has begun in Tokyo, but not yet in New York.
        (
            "2026-12-31 16:00",
            "America/New_York",
            "month",
            {"month": 1, "year": 2027},
        ),
    ],
)
def test_period_in_the_future_is_an_error(
    now: str, timezone: str, period: str, arguments: dict[str, Any]
):
    with pytest.raises(PeriodError, match="in the future"):
        compute_calendar(now, timezone, period, **arguments)


def test_month_that_begins_before_the_calendar_is_an_error():
    # In UTC this would be in the year 0.
    with pytest.raises(PeriodError, match="year 1"):
        compute_calendar("2026-12-26 10:30", "Asia/Tokyo", "month", month=1, year=1)


@pytest.mark.parametrize(
    ("now", "timezone", "arguments", "start", "end"),
    [
        # Without a day it is the night of today.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {},
            "2026-12-25 23:00",
            "2026-12-26 05:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"day": "11-05"},
            "2026-11-04 23:00",
            "2026-11-05 05:00",
        ),
        # Already 1 January in Tokyo.
        ("2026-12-31 23:30", "Asia/Tokyo", {}, "2026-12-31 15:00", "2026-12-31 21:00"),
        (
            "2027-01-05 10:30",
            "Europe/Berlin",
            {"day": "12-31"},
            "2026-12-30 23:00",
            "2026-12-31 05:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"day": "11-05", "year": 2024},
            "2024-11-04 23:00",
            "2024-11-05 05:00",
        ),
        # Clocks changed at 02:00 and at 03:00: 5 and 7 hours.
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"day": "03-29"},
            "2026-03-28 23:00",
            "2026-03-29 04:00",
        ),
        (
            "2026-12-26 10:30",
            "Europe/Berlin",
            {"day": "10-25"},
            "2026-10-24 22:00",
            "2026-10-25 05:00",
        ),
    ],
)
def test_night_is_from_midnight_to_six_of_one_day(
    now: str, timezone: str, arguments: dict[str, Any], start: str, end: str
):
    assert compute_calendar(now, timezone, "night", **arguments) == (start, end)


def test_night_that_has_not_finished_is_cut_at_now():
    now = datetime(2026, 12, 26, 3, 30, tzinfo=UTC)

    interval = compute(PERIOD.validate_python({"kind": "night"}), now)

    assert interval is not None
    assert (interval.end, interval.unfinished) == (now, True)


@pytest.mark.parametrize(
    "arguments", [{"day": "02-30"}, {"day": "11-05", "year": 2027}]
)
def test_night_that_does_not_exist_or_has_not_begun_is_an_error(
    arguments: dict[str, Any],
):
    with pytest.raises(PeriodError):
        compute_calendar("2026-12-26 10:30", "UTC", "night", **arguments)
