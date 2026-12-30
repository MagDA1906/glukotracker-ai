from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.services.analytics.time_in_range import calculate_time_in_range


def test_time_in_range_with_all_measurements_in_range():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start, Decimal("5.0")),
        (start + timedelta(minutes=5), Decimal("6.0")),
        (start + timedelta(minutes=10), Decimal("7.0")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=15),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.tir_percentage == Decimal("100")
    assert result.in_range_duration == timedelta(minutes=15)
    assert result.valid_duration == timedelta(minutes=15)


def test_time_in_range_limits_measurement_duration_by_max_gap():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start, Decimal("5.0")),
        (start + timedelta(minutes=20), Decimal("12.0")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=30),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.in_range_duration == timedelta(minutes=15)
    assert result.above_range_duration == timedelta(minutes=10)
    assert result.valid_duration == timedelta(minutes=25)
    assert result.tir_percentage == Decimal("60")


def test_time_in_range_with_measurements_below_range():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start, Decimal("3.0")),
        (start + timedelta(minutes=5), Decimal("3.5")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=10),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.below_range_duration == timedelta(minutes=10)
    assert result.in_range_duration == timedelta(0)
    assert result.above_range_duration == timedelta(0)
    assert result.valid_duration == timedelta(minutes=10)
    assert result.tir_percentage == Decimal("0")


def test_time_in_range_with_measurements_above_range():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start, Decimal("11.0")),
        (start + timedelta(minutes=5), Decimal("12.0")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=10),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.above_range_duration == timedelta(minutes=10)
    assert result.in_range_duration == timedelta(0)
    assert result.below_range_duration == timedelta(0)
    assert result.valid_duration == timedelta(minutes=10)
    assert result.tir_percentage == Decimal("0")


def test_time_in_range_with_no_measurements():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    result = calculate_time_in_range(
        measurements=[],
        start=start,
        end=start + timedelta(minutes=30),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.in_range_duration == timedelta(0)
    assert result.below_range_duration == timedelta(0)
    assert result.above_range_duration == timedelta(0)
    assert result.valid_duration == timedelta(0)
    assert result.tir_percentage is None


def test_time_in_range_includes_boundary_values():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start, Decimal("3.9")),
        (start + timedelta(minutes=5), Decimal("10.0")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=10),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.in_range_duration == timedelta(minutes=10)
    assert result.below_range_duration == timedelta(0)
    assert result.above_range_duration == timedelta(0)
    assert result.valid_duration == timedelta(minutes=10)
    assert result.tir_percentage == Decimal("100")


def test_time_in_range_uses_measurement_before_start():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    measurements = [
        (start - timedelta(minutes=5), Decimal("5.0")),
        (start + timedelta(minutes=5), Decimal("6.0")),
    ]

    result = calculate_time_in_range(
        measurements=measurements,
        start=start,
        end=start + timedelta(minutes=10),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    assert result.in_range_duration == timedelta(minutes=10)
    assert result.valid_duration == timedelta(minutes=10)
    assert result.tir_percentage == Decimal("100")


def test_time_in_range_rejects_invalid_period():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="Start must be earlier than end"):
        calculate_time_in_range(
            measurements=[],
            start=start,
            end=start,
            lower_bound=Decimal("3.9"),
            upper_bound=Decimal("10.0"),
        )


def test_time_in_range_rejects_invalid_bounds():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    with pytest.raises(
        ValueError,
        match="Lower bound must be less than upper bound",
    ):
        calculate_time_in_range(
            measurements=[],
            start=start,
            end=start + timedelta(minutes=10),
            lower_bound=Decimal("10.0"),
            upper_bound=Decimal("3.9"),
        )


def test_time_in_range_rejects_non_positive_max_gap():
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="Max gap must be positive"):
        calculate_time_in_range(
            measurements=[],
            start=start,
            end=start + timedelta(minutes=10),
            lower_bound=Decimal("3.9"),
            upper_bound=Decimal("10.0"),
            max_gap=timedelta(0),
        )


def test_time_in_range_rejects_duplicate_timestamps():
    timestamp = datetime(2026, 1, 1, 10, 0)

    measurements = [
        (timestamp, Decimal("5.0")),
        (timestamp, Decimal("6.0")),
    ]

    with pytest.raises(
        ValueError,
        match="Measurement timestamps must be unique",
    ):
        calculate_time_in_range(
            measurements=measurements,
            start=timestamp,
            end=timestamp + timedelta(minutes=15),
            lower_bound=Decimal("3.9"),
            upper_bound=Decimal("10.0"),
        )


def moment(time: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-15T{time}+00:00")


def in_five(*times: str) -> list[tuple[str, str]]:
    return [(time, "5.0") for time in times]


@pytest.mark.parametrize(
    ("end", "measurements", "in_range", "below", "above", "coverage"),
    [
        # Gaps of 15 and 16 minutes: 59 of 60 minutes are covered.
        (
            "11:00",
            in_five("10:00", "10:15", "10:31", "10:46"),
            *("100.00", "0.00", "0.00", "98.33"),
        ),
        # The one before the period does not hold into it any more.
        (
            "11:00",
            [("09:45", "12.0"), *in_five("10:10", "10:20", "10:30", "10:40")],
            *("100.00", "0.00", "0.00", "75.00"),
        ),
        # The one before the period holds into it for 5 minutes.
        (
            "11:00",
            [("09:50", "12.0"), *in_five("10:10", "10:20", "10:30", "10:40")],
            *("90.00", "0.00", "10.00", "83.33"),
        ),
        (
            "10:41",
            [
                *in_five("10:00:00", "10:10:00"),
                ("10:20:30", "12.0"),
                ("10:30:30", "3.0"),
            ],
            *("50.00", "25.61", "24.39", "100.00"),
        ),
        # Values equal to a limit are in range.
        (
            "10:50",
            [
                *(("10:00", "3.89"), ("10:10", "3.9"), ("10:20", "7.0")),
                *(("10:30", "10.0"), ("10:40", "10.01")),
            ],
            *("60.00", "20.00", "20.00", "100.00"),
        ),
        # 5 + 15 + 10 + 12 of 60 minutes.
        (
            "11:00",
            in_five("10:00", "10:05", "10:38", "10:48"),
            *("100.00", "0.00", "0.00", "70.00"),
        ),
        # 1749 of 2500 seconds.
        (
            "10:41:40",
            in_five("10:00", "10:05", "10:32:31", "10:35"),
            *("100.00", "0.00", "0.00", "69.96"),
        ),
    ],
)
def test_percentages_of_written_out_examples(
    end: str,
    measurements: list[tuple[str, str]],
    in_range: str,
    below: str,
    above: str,
    coverage: str,
):
    result = calculate_time_in_range(
        [(moment(time), Decimal(value)) for time, value in measurements],
        start=moment("10:00"),
        end=moment(end),
        lower_bound=Decimal("3.9"),
        upper_bound=Decimal("10.0"),
    )

    percentages = [
        result.in_range_percentage,
        result.below_range_percentage,
        result.above_range_percentage,
        result.coverage_percentage,
    ]
    assert all(percentage is not None for percentage in percentages)
    assert [f"{percentage:.2f}" for percentage in percentages] == [
        *(in_range, below, above, coverage)
    ]
