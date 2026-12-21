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
