from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.services.analytics.time_in_range import TargetRange, calculate_time_in_range
from app.services.assistant.durations import format_duration
from app.services.assistant.periods import Interval
from app.services.assistant.tools import PeriodTimeInRange, describe_time_in_range


def moment(time: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-15T{time}+00:00")


def described(end: str, *measurements: tuple[str, str]) -> dict[str, Any]:
    """The result for a period that starts at 10:00."""
    interval = Interval(moment("10:00"), moment(end))
    limits = TargetRange(Decimal("3.9"), Decimal("10.0"))
    statistics = calculate_time_in_range(
        [(moment(time), Decimal(value)) for time, value in measurements],
        start=interval.start,
        end=interval.end,
        lower_bound=limits.lower_bound,
        upper_bound=limits.upper_bound,
    )
    return describe_time_in_range(
        PeriodTimeInRange(interval, limits, statistics), ZoneInfo("UTC")
    )


def in_five(*times: str) -> list[tuple[str, str]]:
    return [(time, "5.0") for time in times]


@pytest.mark.parametrize(
    ("end", "measurements", "in_range", "below", "above", "covered", "low_coverage"),
    [
        (
            "11:00",
            in_five("10:00", "10:15", "10:31", "10:46"),
            ("59 min", 100.0),
            ("0 min", 0.0),
            ("0 min", 0.0),
            ("59 min", 98.3),
            False,
        ),
        (
            "11:00",
            [("09:45", "12.0"), *in_five("10:10", "10:20", "10:30", "10:40")],
            ("45 min", 100.0),
            ("0 min", 0.0),
            ("0 min", 0.0),
            ("45 min", 75.0),
            False,
        ),
        # 20 min 30 s each: rounded on their own, they do not add up to 41.
        (
            "10:41",
            [
                *in_five("10:00:00", "10:10:00"),
                ("10:20:30", "12.0"),
                ("10:30:30", "12.0"),
            ],
            ("21 min", 50.0),
            ("0 min", 0.0),
            ("21 min", 50.0),
            ("41 min", 100.0),
            False,
        ),
        # 5 + 15 + 10 + 12 of 60 minutes are exactly 70%.
        (
            "11:00",
            in_five("10:00", "10:05", "10:38", "10:48"),
            ("42 min", 100.0),
            ("0 min", 0.0),
            ("0 min", 0.0),
            ("42 min", 70.0),
            False,
        ),
        # 1749 of 2500 seconds are 69.96%.
        (
            "10:41:40",
            in_five("10:00", "10:05", "10:32:31", "10:35"),
            ("29 min", 100.0),
            ("0 min", 0.0),
            ("0 min", 0.0),
            ("29 min", 70.0),
            True,
        ),
    ],
    ids=["gaps of 15 and 16 minutes", "expired", "rounding", "70%", "69.96%"],
)
def test_time_in_range_of_written_out_examples(
    end: str,
    measurements: list[tuple[str, str]],
    in_range: tuple[str, float],
    below: tuple[str, float],
    above: tuple[str, float],
    covered: tuple[str, float],
    low_coverage: bool,
):
    result = described(end, *measurements)

    assert (result["in_range_duration"], result["in_range_percentage"]) == in_range
    assert (result["below_range_duration"], result["below_range_percentage"]) == below
    assert (result["above_range_duration"], result["above_range_percentage"]) == above
    assert (result["covered_duration"], result["coverage_percentage"]) == covered
    assert result["low_coverage"] is low_coverage


@pytest.mark.parametrize(
    ("duration", "text"),
    [
        (timedelta(0), "0 min"),
        (timedelta(seconds=29, microseconds=999_999), "0 min"),
        (timedelta(seconds=30), "1 min"),
        (timedelta(minutes=20), "20 min"),
        # Rounded before it is split into hours and minutes.
        (timedelta(minutes=59, seconds=29), "59 min"),
        (timedelta(minutes=59, seconds=30), "1 h"),
        (timedelta(hours=51), "51 h"),
        (timedelta(hours=51, minutes=5), "51 h 5 min"),
        (timedelta(days=21, hours=14, minutes=5), "518 h 5 min"),
    ],
)
def test_duration_is_given_in_hours_and_minutes(duration: timedelta, text: str):
    assert format_duration(duration) == text
