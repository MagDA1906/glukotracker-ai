from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class GlucoseStatistics:
    mean: Decimal | None
    minimum: Decimal | None
    maximum: Decimal | None
    count: int


@dataclass(frozen=True)
class ComparedValues:
    """One statistic, such as the mean, of two periods."""

    first: Decimal
    second: Decimal

    @property
    def difference(self) -> Decimal:
        return abs(self.first - self.second)


@dataclass(frozen=True)
class StatisticsComparison:
    mean: ComparedValues
    minimum: ComparedValues
    maximum: ComparedValues


def calculate_statistics(
    values: list[Decimal],
) -> GlucoseStatistics:
    if not values:
        return GlucoseStatistics(
            mean=None,
            minimum=None,
            maximum=None,
            count=0,
        )

    return GlucoseStatistics(
        mean=sum(values, Decimal(0)) / len(values),
        minimum=min(values),
        maximum=max(values),
        count=len(values),
    )


def compare_statistics(
    first: GlucoseStatistics, second: GlucoseStatistics
) -> StatisticsComparison | None:
    """Return None if there are no values to compare."""
    if (
        first.mean is None
        or first.minimum is None
        or first.maximum is None
        or second.mean is None
        or second.minimum is None
        or second.maximum is None
    ):
        return None

    return StatisticsComparison(
        mean=ComparedValues(first.mean, second.mean),
        minimum=ComparedValues(first.minimum, second.minimum),
        maximum=ComparedValues(first.maximum, second.maximum),
    )
