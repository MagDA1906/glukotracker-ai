from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.analytics.statistics import calculate_statistics
from app.services.assistant.periods import Interval
from app.services.assistant.tools import (
    UNFINISHED_NOTE,
    VALUES_NOTE,
    PeriodStatistics,
    describe_for_model,
    describe_statistics,
)

NOW = datetime(2026, 12, 15, 20, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 15, tzinfo=UTC)


def measured(start: datetime, end: datetime, value: str) -> PeriodStatistics:
    return PeriodStatistics(
        Interval(start, end), calculate_statistics([Decimal(value)] * 4)
    )


HOURS_12 = measured(NOW - timedelta(hours=12), NOW, "8.25")
HOURS_3 = measured(NOW - timedelta(hours=3), NOW, "8.34")
YESTERDAY = measured(MIDNIGHT - timedelta(days=1), MIDNIGHT, "7.00")


def test_periods_with_the_same_days_are_told_apart_by_their_bounds():
    result = describe_statistics(HOURS_3, ZoneInfo("UTC"), earlier=[HOURS_12])

    # Both means are 8.3 and both periods have only this day.
    [comparison] = describe_for_model(result)["compared_with"]
    assert comparison["start"] == "2026-12-15T08:00:00+00:00"
    assert comparison["mean"]["higher_in"]["start"] == "2026-12-15T17:00:00+00:00"


def test_earlier_periods_with_the_same_days_are_told_apart_by_their_bounds():
    result = describe_statistics(
        YESTERDAY, ZoneInfo("UTC"), earlier=[HOURS_12, HOURS_3]
    )

    comparisons = describe_for_model(result)["compared_with"]
    assert [comparison["start"] for comparison in comparisons] == [
        "2026-12-15T08:00:00+00:00",
        "2026-12-15T17:00:00+00:00",
    ]


def test_bounds_are_left_out_if_the_days_tell_the_periods_apart():
    result = describe_statistics(HOURS_3, ZoneInfo("UTC"), earlier=[YESTERDAY])

    assert "start" not in str(describe_for_model(result))


def test_model_is_told_both_that_the_period_goes_on_and_not_to_calculate():
    result = describe_statistics(HOURS_3, ZoneInfo("UTC"))

    given = describe_for_model(result, unfinished=True)

    assert given["note"] == f"{UNFINISHED_NOTE} {VALUES_NOTE}"
    assert describe_for_model(result)["note"] == VALUES_NOTE
