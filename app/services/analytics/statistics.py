from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class GlucoseStatistics:
    mean: Decimal | None
    minimum: Decimal | None
    maximum: Decimal | None
    count: int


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
