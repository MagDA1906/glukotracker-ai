"""What the backend states, and what the model is told about it."""

import re
from datetime import UTC, datetime

import pytest

from app.services.assistant.facts import Fact
from tests.unit.explanations import facts_of


def texts(facts: dict[str, Fact]) -> dict[str, str]:
    return {name: fact.text for name, fact in facts.items()}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "Какой был средний сахар в ноябре?",
            {"period": "1–30 ноября 2026 года", "average": "7,3 ммоль/л"},
        ),
        (
            "What was my average in November?",
            {"period": "1–30 November 2026", "average": "7.3 mmol/L"},
        ),
    ],
)
def test_facts_are_the_average_and_its_period(question: str, expected: dict[str, str]):
    assert texts(facts_of(question)) == expected


@pytest.mark.parametrize(
    ("wording", "text"),
    [
        ("yesterday", "14 December 2026"),
        ("today", "15 December 2026, the period has not finished yet"),
        ("с начала месяца", "1–15 декабря 2026 года, период ещё не закончился"),
        ("last year", "1 January – 31 December 2025"),
        ("from 28 November to 5 December", "28 November – 5 December 2026"),
        ("from 28 December to 3 January", "28 December 2025 – 3 January 2026"),
        (
            "с 28 декабря по 3 января",
            "28 декабря 2025 года – 3 января 2026 года",
        ),
        ("on 5 November 2025", "5 November 2025"),
        (
            "in the last 3 hours",
            "the last 3 hours from 09:00 to 12:00 on 15 December 2026",
        ),
        ("за час", "последний час с 11:00 до 12:00 15 декабря 2026 года"),
        (
            "in the past week",
            "the last week from 12:00 on 8 December to 12:00 on 15 December 2026",
        ),
        (
            "за неделю",
            "последнюю неделю с 12:00 8 декабря до 12:00 15 декабря 2026 года",
        ),
        (
            "за сутки",
            "последние 24 часа с 12:00 14 декабря до 12:00 15 декабря 2026 года",
        ),
        (
            "за полгода",
            "последние 6 месяцев с 12:00 15 июня до 12:00 15 декабря 2026 года",
        ),
        (
            "за 2 дня",
            "последние 2 дня с 12:00 13 декабря до 12:00 15 декабря 2026 года",
        ),
        (
            "за 12 дней",
            "последние 12 дней с 12:00 3 декабря до 12:00 15 декабря 2026 года",
        ),
        (
            "за 22 дня",
            "последние 22 дня с 12:00 23 ноября до 12:00 15 декабря 2026 года",
        ),
        (
            "for the last year",
            "the last 12 months from 12:00 on 15 December 2025 to 12:00 on 15"
            " December 2026",
        ),
        ("", "1 November 2025 – 15 December 2026"),
        ("прошлой ночью", "с 00:00 до 06:00 15 декабря 2026 года"),
        ("last night", "from 00:00 to 06:00 on 15 December 2026"),
        (
            "on the night of 5 November",
            "the night from 00:00 to 06:00 on 5 November 2026",
        ),
        ("в ночь с 5 на 6 ноября", "ночь с 00:00 до 06:00 6 ноября 2026 года"),
    ],
)
def test_dates_of_a_period(wording: str, text: str):
    russian = re.search("[а-я]", wording) is not None
    question = f"{'Средний сахар' if russian else 'My average'} {wording}"

    assert texts(facts_of(question))["period"] == text


def test_night_that_has_not_finished_says_so():
    now = datetime(2026, 12, 15, 3, 20, tzinfo=UTC)

    facts = texts(facts_of("Средний сахар ночью", now=now))

    assert facts["period"] == (
        "с 00:00 до 03:20 15 декабря 2026 года, период ещё не закончился"
    )


def test_days_and_times_are_those_of_the_user():
    # Already the 16th in Tokyo.
    now = datetime(2026, 12, 15, 16, tzinfo=UTC)

    facts = texts(facts_of("My average today", now=now, timezone="Asia/Tokyo"))

    assert facts["period"].startswith("16 December 2026")


@pytest.mark.parametrize(
    ("count", "russian", "english"),
    [
        (0, "0 измерений – слишком мало", "0 measurements, too few"),
        (1, "1 измерение – слишком мало", "1 measurement, too few"),
        (3, "3 измерения – слишком мало", "3 measurements, too few"),
    ],
)
def test_too_few_measurements_replace_the_average(
    count: int, russian: str, english: str
):
    for question, text in [
        ("Средний сахар в октябре", russian),
        ("My average in October", english),
    ]:
        facts = texts(facts_of(question, count=count, coverage="1"))
        assert facts.keys() == {"period", "too_few"}
        assert facts["too_few"].startswith(text)


@pytest.mark.parametrize(
    ("coverage", "text"), [("70", None), ("69.96", "70.0%"), ("33.33", "33.3%")]
)
def test_coverage_is_a_fact_only_if_it_is_low(coverage: str, text: str | None):
    facts = facts_of("My average in November", coverage=coverage)

    assert texts(facts).get("coverage") == text


@pytest.mark.parametrize(
    ("question", "name"),
    [
        ("Средний сахар", "за всё время ({period})"),
        ("My average", "for all your data ({period})"),
        ("Средний сахар за день", "сегодня ({period})"),
        ("My average yesterday", "yesterday ({period})"),
        ("Средний сахар с начала недели", "на этой неделе ({period})"),
        ("Средний сахар за прошлый месяц", "в прошлом месяце ({period})"),
        ("My average last year", "last year ({period})"),
        ("Средний сахар за ноябрь", "в ноябре ({period})"),
        ("November average", "in November ({period})"),
        ("Средний сахар ночью", "прошлой ночью ({period})"),
        ("My average last night", "last night ({period})"),
        # Their names have a number.
        ("Средний сахар за неделю", "за {period}"),
        ("My average in 2025", "for {period}"),
        ("My average on the night of 5 November", "for {period}"),
    ],
)
def test_model_is_told_what_to_call_the_period(question: str, name: str):
    assert f'"{name}"' in facts_of(question)["period"].meaning


@pytest.mark.parametrize(
    "question",
    [
        "Средний сахар за последние 14 дней",
        "Средний сахар с 5 по 12 ноября",
        "My average in November 2025",
        "My average last night",
    ],
)
@pytest.mark.parametrize("count", [3, 100])
def test_model_is_told_no_value_and_no_date(question: str, count: int):
    for fact in facts_of(question, count=count, coverage="12").values():
        assert not re.search(r"\d", fact.meaning)
