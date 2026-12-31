from decimal import Decimal

from app.services.analytics.statistics import (
    calculate_statistics,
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
