"""What the backend states, and what the model is told about it."""

import re
from datetime import UTC, datetime

import pytest

from app.services.analytics.data_range import DataRange
from app.services.assistant.facts import Fact, FactKind
from tests.unit.explanations import facts_of, glucose, times


def texts(facts: dict[str, Fact]) -> dict[str, str]:
    return {name: fact.text for name, fact in facts.items()}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "Какой был сахар в ноябре?",
            {
                "p1": "1–30 ноября 2026 года",
                "p1_mean": "7,3 ммоль/л",
                "p1_minimum": "4,1 ммоль/л",
                "p1_maximum": "12,8 ммоль/л",
                "limits": "3,9–10,0 ммоль/л",
                "p1_in_range_percentage": "62,5%",
                "p1_below_range_percentage": "6,9%",
                "p1_above_range_percentage": "30,6%",
            },
        ),
        (
            "Compare November with last week",
            {
                "p1": "1–30 November 2026",
                "p1_mean": "7.3 mmol/L",
                "limits": "3.9–10.0 mmol/L",
                "p1_in_range_percentage": "62.5%",
                "p2": "7–13 December 2026",
                "p2_mean": "6.9 mmol/L",
                "p2_in_range_percentage": "85.0%",
                "p2_coverage": "13.3%",
                "p1_mean_than_p2": "0.4 mmol/L higher",
                "p1_in_range_than_p2": "22.5 percentage points lower",
            },
        ),
        (
            "Сравни среднее в ноябре и на прошлой неделе",
            {
                "p1": "1–30 ноября 2026 года",
                "p1_mean": "7,3 ммоль/л",
                "p2": "7–13 декабря 2026 года",
                "p2_mean": "6,9 ммоль/л",
                "p1_mean_than_p2": "на 0,4 ммоль/л больше",
            },
        ),
        (
            "Сколько часов я был ниже 5 в ноябре?",
            {
                "p1": "1–30 ноября 2026 года",
                "limits": "5,0–10,0 ммоль/л",
                "p1_below_range_duration": "10 ч из 144 ч с данными",
            },
        ),
        (
            "How long was I in range in November?",
            {
                "p1": "1–30 November 2026",
                "limits": "3.9–10.0 mmol/L",
                "p1_in_range_duration": "90 h out of 144 h with data",
            },
        ),
        (
            "Сколько у меня измерений в ноябре?",
            {"p1": "1–30 ноября 2026 года", "p1_measurement_count": "8640 измерений"},
        ),
    ],
)
def test_facts_are_the_values_of_the_question_and_what_belongs_to_them(
    question: str, expected: dict[str, str]
):
    assert texts(facts_of(question)) == expected


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("My average yesterday", "14 December 2026"),
        ("My average today", "15 December 2026, the period has not finished yet"),
        ("Средний сахар с начала месяца", "1–15 декабря 2026 года, период ещё не"),
        ("My average last year", "1 January – 31 December 2025"),
        ("My average from 28 November to 5 December", "28 November – 5 December 2026"),
        (
            "My average from 28 December to 3 January",
            "28 December 2025 – 3 January 2026",
        ),
        (
            "Средний сахар с 28 декабря по 3 января",
            "28 декабря 2025 года – 3 января 2026 года",
        ),
        ("My average on 5 November 2025", "5 November 2025"),
        (
            "My average in the last 3 hours",
            "the last 3 hours from 09:00 to 12:00 on 15 December 2026",
        ),
        (
            "Средний сахар за последний час",
            "последний час с 11:00 до 12:00 15 декабря 2026 года",
        ),
        (
            "My average in the past week",
            "the last week from 12:00 on 8 December to 12:00 on 15 December 2026",
        ),
        (
            "Средний сахар за последнюю неделю",
            "последнюю неделю с 12:00 8 декабря до 12:00 15 декабря 2026 года",
        ),
        ("Средний сахар за последние 2 дня", "последние 2 дня с 12:00 13 декабря"),
        ("Средний сахар за последние 5 дней", "последние 5 дней с 12:00 10 декабря"),
        ("Средний сахар за последние 12 дней", "последние 12 дней с 12:00 3 декабря"),
        ("Средний сахар за последние 22 дня", "последние 22 дня с 12:00 23 ноября"),
        (
            "My average in the last 12 months",
            "the last 12 months from 12:00 on 15 December 2025 to 12:00 on 15"
            " December 2026",
        ),
        ("My average", "1 November 2025 – 15 December 2026"),
    ],
)
def test_dates_of_a_period(question: str, text: str):
    assert texts(facts_of(question))["p1"].startswith(text)


def test_days_and_times_are_those_of_the_user():
    # Already the 16th in Tokyo.
    now = datetime(2026, 12, 15, 16, tzinfo=UTC)

    facts = texts(facts_of("My average today", now=now, timezone="Asia/Tokyo"))

    assert facts["p1"].startswith("16 December 2026")


@pytest.mark.parametrize(
    ("means", "reference", "english", "russian"),
    [
        (
            ("7.30", "6.90"),
            "p1_mean_than_p2",
            "0.4 mmol/L higher",
            "на 0,4 ммоль/л больше",
        ),
        (
            ("6.90", "7.30"),
            "p1_mean_than_p2",
            "0.4 mmol/L lower",
            "на 0,4 ммоль/л меньше",
        ),
        # Both are 8.3 after rounding.
        (
            ("8.34", "8.25"),
            "p1_mean_than_p2",
            "0.1 mmol/L higher",
            "на 0,1 ммоль/л больше",
        ),
        (
            ("8.25", "8.34"),
            "p1_mean_than_p2",
            "0.1 mmol/L lower",
            "на 0,1 ммоль/л меньше",
        ),
        # 8.2 and 8.3 after rounding.
        (
            ("8.24", "8.26"),
            "p1_mean_same_as_p2",
            "the same (the difference is below 0.1 mmol/L)",
            "столько же (разница меньше 0,1 ммоль/л)",
        ),
        (
            ("8.00", "8.00"),
            "p1_mean_same_as_p2",
            "the same (the difference is below 0.1 mmol/L)",
            "столько же (разница меньше 0,1 ммоль/л)",
        ),
    ],
)
def test_direction_follows_the_exact_values(
    means: tuple[str, str], reference: str, english: str, russian: str
):
    data = (glucose(means[0]), glucose(means[1]))

    for question, text in [
        ("Compare my average in October and November", english),
        ("Сравни среднее в октябре и ноябре", russian),
    ]:
        facts = facts_of(question, statistics=data)
        [difference] = [f for f in facts.values() if f.kind is FactKind.DIFFERENCE]
        assert (difference.reference, difference.text) == (reference, text)
        word = "the same" if "same" in reference else text_direction(english)
        assert f"in October is {word}" in difference.meaning


def text_direction(text: str) -> str:
    return text.split()[-1]


@pytest.mark.parametrize(
    ("count", "russian", "english"),
    [
        (0, "0 измерений – слишком мало", "0 measurements, too few"),
        (1, "1 измерение – слишком мало", "1 measurement, too few"),
        (3, "3 измерения – слишком мало", "3 measurements, too few"),
    ],
)
def test_too_few_measurements_replace_every_value(
    count: int, russian: str, english: str
):
    few = (glucose(count=count), glucose())

    for question, text in [
        ("Сравни среднее в октябре и ноябре", russian),
        ("Compare my average in October and November", english),
    ]:
        facts = texts(facts_of(question, statistics=few))
        assert facts.keys() == {"p1", "p1_too_few", "p2", "p2_mean"}
        assert facts["p1_too_few"].startswith(text)


def test_three_periods_are_not_compared():
    facts = facts_of("Compare my average in September, October and November")

    assert facts.keys() == {"p1", "p1_mean", "p2", "p2_mean", "p3", "p3_mean"}


def test_durations_are_not_compared():
    facts = facts_of("How many hours was I in range in October and in November")

    assert not [f for f in facts.values() if f.kind is FactKind.DIFFERENCE]


def test_coverage_is_a_fact_only_if_it_is_low():
    question = "Time in range in November"

    assert "p1_coverage" not in facts_of(question, time_in_range=(times(period=200),))
    assert "p1_coverage" in facts_of(question, time_in_range=(times(period=210),))


def test_data_range():
    data = DataRange(
        datetime(2025, 11, 1, 10, tzinfo=UTC),
        datetime(2026, 12, 3, 12, 30, tzinfo=UTC),
        9,
    )
    empty = DataRange(None, None, 0)
    english, russian = "What period does my data cover?", "За какой период мои данные?"

    assert texts(facts_of(english, data_range=data)) == {
        "data_range": "from 10:00 on 1 November 2025 to 12:30 on 3 December 2026"
    }
    assert texts(facts_of(russian, data_range=data)) == {
        "data_range": "с 10:00 1 ноября 2025 года до 12:30 3 декабря 2026 года"
    }
    assert texts(facts_of(english, data_range=empty)) == {
        "no_data": "there are no measurements"
    }
    assert texts(facts_of(russian, data_range=empty)) == {"no_data": "измерений нет"}


@pytest.mark.parametrize(
    "question",
    [
        "Compare November with last week",
        "Сравни время выше 8,5 в часах в ноябре 2025 года и в ноябре 2026 года",
        "Средний сахар за последние 14 дней и с 5 по 12 ноября",
        "What period does my data cover?",
    ],
)
def test_model_is_told_no_value_and_no_date(question: str):
    for fact in facts_of(question).values():
        assert not re.search(r"\d", re.sub(r"\{p\d\}", "", fact.meaning))
        assert re.fullmatch(r"[a-z_]+|p\d[a-z_]*(?:_p2)?", fact.reference)
