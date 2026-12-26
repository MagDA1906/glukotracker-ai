from datetime import UTC, datetime

import pytest

from app.services.analytics.data_range import DataRange
from app.services.assistant.periods import (
    AllData,
    Interval,
    LastDays,
    LastHours,
    Period,
    PeriodError,
    compute_interval,
)

NOW = datetime(2026, 12, 26, 10, 30, 15, 123456, tzinfo=UTC)
EMPTY = DataRange(None, None, 0)


def data_range(first: datetime, last: datetime) -> DataRange:
    return DataRange(first, last, 2)


@pytest.mark.parametrize(
    ("period", "start"),
    [
        (
            LastDays(period="last_days", n=1),
            datetime(2026, 12, 25, 10, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastDays(period="last_days", n=30),
            datetime(2026, 11, 26, 10, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastHours(period="last_hours", n=1),
            datetime(2026, 12, 26, 9, 30, 15, 123456, tzinfo=UTC),
        ),
        (
            LastHours(period="last_hours", n=36),
            datetime(2026, 12, 24, 22, 30, 15, 123456, tzinfo=UTC),
        ),
    ],
    ids=str,
)
def test_last_days_and_hours_are_exact_durations_until_now(
    period: Period, start: datetime
):
    # The data does not matter: the period can be outside of it.
    assert compute_interval(period, now=NOW, data_range=EMPTY) == Interval(start, NOW)


@pytest.mark.parametrize("n", [10**6, 10**30])
def test_period_before_the_calendar_is_an_error(n: int):
    with pytest.raises(PeriodError):
        compute_interval(LastDays(period="last_days", n=n), now=NOW, data_range=EMPTY)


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
    interval = compute_interval(
        AllData(period="all_data"), now=NOW, data_range=data_range(FIRST, last)
    )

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
    assert (
        compute_interval(AllData(period="all_data"), now=NOW, data_range=data) is None
    )
