from decimal import Decimal

import pytest

from app.services.analytics.statistics import (
    ComparedValues,
    StatisticsComparison,
    calculate_statistics,
    compare_statistics,
)


def test_calculate_statistics():
    values = [
        Decimal("4.10"),
        Decimal("6.20"),
        Decimal("8.50"),
    ]

    result = calculate_statistics(values)

    assert result.mean == Decimal("6.266666666666666666666666667")
    assert result.minimum == Decimal("4.10")
    assert result.maximum == Decimal("8.50")
    assert result.count == 3


def test_calculate_statistics_with_single_value():
    values = [Decimal("5.50")]

    result = calculate_statistics(values)

    assert result.mean == Decimal("5.50")
    assert result.minimum == Decimal("5.50")
    assert result.maximum == Decimal("5.50")
    assert result.count == 1


def test_calculate_statistics_with_empty_values():
    result = calculate_statistics([])

    assert result.mean is None
    assert result.minimum is None
    assert result.maximum is None
    assert result.count == 0


def test_comparison_has_the_values_and_a_difference_without_a_sign():
    october = calculate_statistics([Decimal("4.10"), Decimal("6.30")])
    november = calculate_statistics([Decimal("5.00"), Decimal("6.00")])

    comparison = compare_statistics(october, november)

    assert comparison == StatisticsComparison(
        mean=ComparedValues(Decimal("5.20"), Decimal("5.50")),
        minimum=ComparedValues(Decimal("4.10"), Decimal("5.00")),
        maximum=ComparedValues(Decimal("6.30"), Decimal("6.00")),
    )
    assert comparison.mean.difference == Decimal("0.30")
    assert comparison.maximum.difference == Decimal("0.30")


@pytest.mark.parametrize(
    ("values", "others"),
    [([], [Decimal("5.50")]), ([Decimal("5.50")], []), ([], [])],
)
def test_there_is_no_comparison_without_values(
    values: list[Decimal], others: list[Decimal]
):
    statistics, other = calculate_statistics(values), calculate_statistics(others)

    assert compare_statistics(statistics, other) is None
