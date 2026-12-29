from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.services.analytics.statistics import ComparedValues

# The time a measurement is valid for, unless the next one comes earlier.
DEFAULT_MAX_GAP = timedelta(minutes=15)


@dataclass(frozen=True)
class TargetRange:
    """The glucose limits in mmol/L. Values equal to a limit are within it."""

    lower_bound: Decimal = Decimal("3.9")
    upper_bound: Decimal = Decimal("10.0")


@dataclass(frozen=True)
class TimeInRangeStatistics:
    in_range_duration: timedelta
    below_range_duration: timedelta
    above_range_duration: timedelta
    valid_duration: timedelta
    # For the endpoint, whose response must not change. in_range_percentage is exact.
    tir_percentage: Decimal | None
    period_duration: timedelta
    # Without the last one before the period, although it can hold into it.
    measurement_count: int

    @property
    def in_range_percentage(self) -> Decimal | None:
        return _percentage(self.in_range_duration, self.valid_duration)

    @property
    def below_range_percentage(self) -> Decimal | None:
        return _percentage(self.below_range_duration, self.valid_duration)

    @property
    def above_range_percentage(self) -> Decimal | None:
        return _percentage(self.above_range_duration, self.valid_duration)

    @property
    def coverage_percentage(self) -> Decimal | None:
        return _percentage(self.valid_duration, self.period_duration)


@dataclass(frozen=True)
class TimeInRangeComparison:
    in_range_percentage: ComparedValues
    below_range_percentage: ComparedValues
    above_range_percentage: ComparedValues


def _percentage(part: timedelta, whole: timedelta) -> Decimal | None:
    """Calculate from whole microseconds, because seconds as a float are not exact."""
    if not whole:
        return None

    return Decimal(part // timedelta.resolution * 100) / (whole // timedelta.resolution)


def validate_time_in_range_parameters(
    *,
    start: datetime,
    end: datetime,
    lower_bound: Decimal,
    upper_bound: Decimal,
    max_gap: timedelta,
) -> None:
    if start >= end:
        raise ValueError("Start must be earlier than end")

    if lower_bound >= upper_bound:
        raise ValueError("Lower bound must be less than upper bound")

    if max_gap <= timedelta(0):
        raise ValueError("Max gap must be positive")


def calculate_time_in_range(
    measurements: list[tuple[datetime, Decimal]],
    start: datetime,
    end: datetime,
    lower_bound: Decimal,
    upper_bound: Decimal,
    max_gap: timedelta = DEFAULT_MAX_GAP,
) -> TimeInRangeStatistics:
    validate_time_in_range_parameters(
        start=start,
        end=end,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        max_gap=max_gap,
    )

    measurements = sorted(measurements, key=lambda item: item[0])

    for index in range(1, len(measurements)):
        if measurements[index][0] == measurements[index - 1][0]:
            raise ValueError("Measurement timestamps must be unique")

    in_range_duration = timedelta(0)
    below_range_duration = timedelta(0)
    above_range_duration = timedelta(0)

    for index, (measured_at, value) in enumerate(measurements):
        next_measured_at = (
            measurements[index + 1][0] if index + 1 < len(measurements) else end
        )

        interval_start = max(measured_at, start)
        interval_end = min(
            next_measured_at,
            measured_at + max_gap,
            end,
        )

        if interval_start >= interval_end:
            continue

        duration = interval_end - interval_start

        if value < lower_bound:
            below_range_duration += duration
        elif value > upper_bound:
            above_range_duration += duration
        else:
            in_range_duration += duration

    # Здесь отступ 4 пробела — на одном уровне с for.
    valid_duration = in_range_duration + below_range_duration + above_range_duration

    tir_percentage = (
        Decimal(in_range_duration.total_seconds())
        / Decimal(valid_duration.total_seconds())
        * Decimal("100")
        if valid_duration > timedelta(0)
        else None
    )

    return TimeInRangeStatistics(
        in_range_duration=in_range_duration,
        below_range_duration=below_range_duration,
        above_range_duration=above_range_duration,
        valid_duration=valid_duration,
        tir_percentage=tir_percentage,
        period_duration=end - start,
        measurement_count=sum(
            start <= measured_at < end for measured_at, _ in measurements
        ),
    )


def compare_time_in_range(
    first: TimeInRangeStatistics, second: TimeInRangeStatistics
) -> TimeInRangeComparison | None:
    """Return None if there are no percentages to compare."""
    if (
        first.in_range_percentage is None
        or first.below_range_percentage is None
        or first.above_range_percentage is None
        or second.in_range_percentage is None
        or second.below_range_percentage is None
        or second.above_range_percentage is None
    ):
        return None

    return TimeInRangeComparison(
        in_range_percentage=ComparedValues(
            first.in_range_percentage, second.in_range_percentage
        ),
        below_range_percentage=ComparedValues(
            first.below_range_percentage, second.below_range_percentage
        ),
        above_range_percentage=ComparedValues(
            first.above_range_percentage, second.above_range_percentage
        ),
    )
