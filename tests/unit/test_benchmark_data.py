"""The data of the benchmark, and what it says is right."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from benchmark import data
from benchmark.data import Period, expect, measurements
from benchmark.questions import Benchmark, load

BENCHMARK = load()
NOON = datetime(2026, 12, 1, 12, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return NOON + timedelta(minutes=minutes)


def test_every_period_has_another_average():
    """Otherwise the value of a wrong period could not be recognised."""
    averages = [
        expect("regular", BENCHMARK.period(name)).average for name in BENCHMARK.periods
    ]

    assert len(set(averages)) == len(averages)


def test_the_values_of_a_period_are_distinct():
    for name in BENCHMARK.periods:
        expected = expect("regular", BENCHMARK.period(name))
        assert len({expected.average, expected.minimum, expected.maximum}) == 3


def test_every_period_of_the_benchmark_is_asked_about():
    asked = {question.period for question in BENCHMARK.questions} - {None}

    assert asked == set(BENCHMARK.periods)


def test_the_datasets_cover_low_coverage_and_no_data():
    november = BENCHMARK.period("november")

    assert not expect("regular", november).low_coverage
    assert expect("gaps", november).coverage == Decimal("33.3")
    assert expect("gaps", november).low_coverage
    assert expect("empty", november).count == 0


def test_expected_values_are_calculated_from_the_measurements_of_the_period(
    monkeypatch: pytest.MonkeyPatch,
):
    rows = (
        (at(-5), Decimal("20.0")),
        (at(0), Decimal("5.0")),
        (at(10), Decimal("6.0")),
        (at(40), Decimal("6.1")),
        (at(60), Decimal("20.0")),
    )
    monkeypatch.setattr(data, "measurements", lambda _: rows)

    expected = expect("any", Period(at(0), at(60)))

    assert (expected.count, expected.minimum, expected.maximum) == (
        3,
        Decimal("5.0"),
        Decimal("6.1"),
    )
    assert expected.average == Decimal("5.7")
    # 10 minutes, and twice the 15 that a measurement is valid for.
    assert expected.coverage == Decimal("66.7")


def test_a_measurement_before_the_period_covers_its_beginning(
    monkeypatch: pytest.MonkeyPatch,
):
    rows = ((at(-5), Decimal("5.0")),)
    monkeypatch.setattr(data, "measurements", lambda _: rows)

    expected = expect("any", Period(at(0), at(20)))

    assert expected.count == 0
    assert expected.coverage == Decimal("50.0")


def test_the_measurements_are_the_same_in_every_run():
    regular = measurements("regular")
    measurements.cache_clear()

    assert measurements("regular") == regular


QUESTION = {
    "id": "a",
    "text": "?",
    "language": "en",
    "group": "average",
    "expected": "answer",
    "metric": "average",
    "period": "day",
}
PERIODS = {"day": {"start": "2026-12-01T00:00Z", "end": "2026-12-02T00:00Z"}}


@pytest.mark.parametrize(
    "questions",
    [
        [QUESTION, QUESTION],
        [QUESTION | {"period": "unknown"}],
        [QUESTION | {"metric": None}],
        [QUESTION | {"expected": "refusal"}],
    ],
    ids=["same id", "unknown period", "answer without a metric", "refusal with one"],
)
def test_contradictory_questions_are_rejected(questions: list[dict[str, str]]):
    Benchmark.model_validate({"periods": PERIODS, "question": [QUESTION]})

    with pytest.raises(ValidationError):
        Benchmark.model_validate({"periods": PERIODS, "question": questions})
