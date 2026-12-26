from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

# The time a measurement is valid for, unless the next one comes earlier.
DEFAULT_MAX_GAP = timedelta(minutes=15)


@dataclass(frozen=True)
class TimeInRangeStatistics:
    in_range_duration: timedelta
    below_range_duration: timedelta
    above_range_duration: timedelta
    valid_duration: timedelta
    tir_percentage: Decimal | None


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
    )
