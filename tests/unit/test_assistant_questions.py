from decimal import Decimal
from typing import Any

import pytest

from app.services.assistant.questions import (
    MAX_PERIODS,
    LimitsError,
    NotUnderstoodError,
    read_question,
)

ALL_DATA = {"period": "all_data"}


def month(number: int, year: int | None = None) -> dict[str, Any]:
    return {"period": "month", "month": number} | ({"year": year} if year else {})


def last(unit: str, n: int) -> dict[str, Any]:
    return {"period": f"last_{unit}", "n": n}


def dates(start: str, end: str, year: int | None = None) -> dict[str, Any]:
    period = {"period": "dates", "start": start, "end": end}
    return period | ({"year": year} if year else {})


def named(kind: str) -> dict[str, Any]:
    return {"period": kind}


def periods_of(question: str) -> list[dict[str, Any]]:
    return [
        period.model_dump(exclude_none=True)
        for period in read_question(question).periods
    ]


# The questions of the benchmark (#39), without those that are declined.
BENCHMARK = [
    ("Какой у меня был средний сахар в ноябре?", [month(11)]),
    ("What percentage of the time was I in range in November?", [month(11)]),
    ("Сколько часов я был ниже целевого диапазона в ноябре?", [month(11)]),
    ("What were my lowest and highest glucose values in November?", [month(11)]),
    ("What was my average glucose last calendar week?", [named("previous_week")]),
    (
        "Сколько времени я был в целевом диапазоне на прошлой календарной неделе?",
        [named("previous_week")],
    ),
    (
        "How long was I above the target range last calendar week?",
        [named("previous_week")],
    ),
    (
        "Какой был мой максимальный сахар на прошлой календарной неделе?",
        [named("previous_week")],
    ),
    ("Какой у меня средний сахар за последние 7 дней?", [last("days", 7)]),
    ("What was my time in range in the last 7 days, in percent?", [last("days", 7)]),
    (
        "How many hours in the last 7 days was my glucose between 4 and 8 mmol/L?",
        [last("days", 7)],
    ),
    (
        "Сколько процентов времени я был вне целевого диапазона за последние 7 дней?",
        [last("days", 7)],
    ),
    (
        "What has my average glucose been since the start of the month?",
        [named("this_month")],
    ),
    (
        "Какой у меня процент времени в целевом диапазоне с начала месяца?",
        [named("this_month")],
    ),
    ("Какой самый высокий сахар у меня был с начала месяца?", [named("this_month")]),
    (
        "How long have I been below the target range since the start of the month?",
        [named("this_month")],
    ),
    ("What period does my data cover?", [ALL_DATA]),
    (
        "Сравни процент времени в целевом диапазоне в ноябре и на прошлой"
        " календарной неделе.",
        [month(11), named("previous_week")],
    ),
    ("What was my average glucose yesterday?", [named("yesterday")]),
]


@pytest.mark.parametrize(("question", "periods"), BENCHMARK)
def test_periods_of_the_benchmark_are_read(
    question: str, periods: list[dict[str, Any]]
):
    assert periods_of(question) == periods


@pytest.mark.parametrize(
    ("question", "periods"),
    [
        # Without a period.
        ("Какой у меня средний сахар?", [ALL_DATA]),
        ("What is my time in range?", [ALL_DATA]),
        ("Средний сахар за всё время", [ALL_DATA]),
        ("Average for all my data", [ALL_DATA]),
        ("За какой период у меня есть данные?", [ALL_DATA]),
        ("When does my data start?", [ALL_DATA]),
        ("How many measurements do I have?", [ALL_DATA]),
        ("May I ask for my average?", [ALL_DATA]),
        ("Good morning! What is my average?", [ALL_DATA]),
        # The current week, month and year.
        ("Какой средний сахар в этом месяце?", [named("this_month")]),
        ("Средний сахар с начала этого месяца", [named("this_month")]),
        ("Средний сахар за текущий месяц", [named("this_month")]),
        ("What is my average for the month so far?", [named("this_month")]),
        ("What is my average month to date?", [named("this_month")]),
        ("Average for the current month", [named("this_month")]),
        ("Средняя глюкоза с начала года", [named("this_year")]),
        (
            "Average glucose since the beginning of the year",
            [named("this_year")],
        ),
        ("Время в диапазоне с начала недели", [named("this_week")]),
        ("Time in range this week", [named("this_week")]),
        ("Какой был сахар на этой неделе?", [named("this_week")]),
        # The calendar ones before them.
        ("Максимум за прошлый месяц", [named("previous_month")]),
        ("What was my max last month?", [named("previous_month")]),
        ("Средний сахар за предыдущий месяц", [named("previous_month")]),
        ("Average last year", [named("previous_year")]),
        ("Средний сахар в прошлом году", [named("previous_year")]),
        ("Last week's average", [named("previous_week")]),
        ("Average over the last calendar month", [named("previous_month")]),
        # Counted back from now.
        ("Средний сахар за последний месяц", [last("months", 1)]),
        ("Средний сахар за последнюю неделю", [last("weeks", 1)]),
        ("Average over the past week", [last("weeks", 1)]),
        ("Average over the last week", [last("weeks", 1)]),
        ("Average for the last year", [last("months", 12)]),
        ("Средний сахар за последние 2 года", [last("months", 24)]),
        ("Средний сахар за последние полгода", [last("months", 6)]),
        ("Средний сахар за последние сутки", [last("days", 1)]),
        ("Средний сахар за последние три месяца", [last("months", 3)]),
        ("Average for the last two weeks", [last("weeks", 2)]),
        ("TIR за последние 24 часа", [last("hours", 24)]),
        ("Mean in the last 12 hours", [last("hours", 12)]),
        # Days.
        ("Сколько часов я был в диапазоне вчера?", [named("yesterday")]),
        ("Какой средний сахар сегодня?", [named("today")]),
        ("Yesterday's maximum", [named("yesterday")]),
        # Months and years.
        ("Покажи ноябрь", [month(11)]),
        ("А в ноябре?", [month(11)]),
        ("Сравни минимум и максимум в ноябре", [month(11)]),
        ("November average please", [month(11)]),
        ("Average in May", [month(5)]),
        ("Средний сахар в мае", [month(5)]),
        ("Average in November 2025", [month(11, 2025)]),
        ("Средний сахар в марте 2025 года", [month(3, 2025)]),
        ("Средний сахар за 2025 год", [{"period": "year", "year": 2025}]),
        ("What was my average in 2025?", [{"period": "year", "year": 2025}]),
        # Dates.
        ("Средний сахар с 5 по 12 ноября", [dates("11-05", "11-12")]),
        ("Средний сахар 5–12 ноября", [dates("11-05", "11-12")]),
        ("Average from 5 to 12 November", [dates("11-05", "11-12")]),
        ("Average for Nov 5-12", [dates("11-05", "11-12")]),
        ("Average from November 5 to November 12", [dates("11-05", "11-12")]),
        (
            "Average between November 5 and November 12",
            [dates("11-05", "11-12")],
        ),
        ("Average on November 5th, 2025", [dates("11-05", "11-05", 2025)]),
        ("Какой был сахар 5 ноября?", [dates("11-05", "11-05")]),
        ("Среднее с 28 декабря по 3 января", [dates("12-28", "01-03")]),
        # The year belongs to the end.
        (
            "Среднее с 28 декабря по 3 января 2026 года",
            [dates("12-28", "01-03", 2025)],
        ),
        (
            "Average from December 28, 2025 to January 3, 2026",
            [dates("12-28", "01-03", 2025)],
        ),
        ("Average from 5 to 12 November 2025", [dates("11-05", "11-12", 2025)]),
        # Whether the day exists is checked later, with the year.
        ("Средний сахар 30 февраля", [dates("02-30", "02-30")]),
    ],
)
def test_period_is_read(question: str, periods: list[dict[str, Any]]):
    assert periods_of(question) == periods


@pytest.mark.parametrize(
    ("question", "periods"),
    [
        ("Сравни вчера и сегодня", [named("yesterday"), named("today")]),
        (
            "Compare this month with last month",
            [named("this_month"), named("previous_month")],
        ),
        ("Сравни октябрь и ноябрь", [month(10), month(11)]),
        ("Сравни ноябрь с октябрём", [month(11), month(10)]),
        (
            "Был ли средний сахар в ноябре выше, чем в октябре?",
            [month(11), month(10)],
        ),
        (
            "Средний сахар на этой неделе по сравнению с прошлой неделей",
            [named("this_week"), named("previous_week")],
        ),
        (
            "Was my average higher in November than in October?",
            [month(11), month(10)],
        ),
        (
            "Compare this month with the previous month",
            [named("this_month"), named("previous_month")],
        ),
        (
            "What is the difference between 5 November and 12 November?",
            [dates("11-05", "11-05"), dates("11-12", "11-12")],
        ),
        (
            "Как изменился средний сахар в декабре по сравнению с ноябрём?",
            [month(12), month(11)],
        ),
        ("How did November compare to October?", [month(11), month(10)]),
        (
            "Compare October 2025 and November 2025",
            [month(10, 2025), month(11, 2025)],
        ),
        (
            "Compare September, October and November",
            [month(9), month(10), month(11)],
        ),
        (
            "Compare 2024 and 2025",
            [{"period": "year", "year": 2024}, {"period": "year", "year": 2025}],
        ),
        (
            "Compare 5 November with 12 November",
            [dates("11-05", "11-05"), dates("11-12", "11-12")],
        ),
        # Named twice.
        ("Average in November and time in range in November", [month(11)]),
    ],
)
def test_all_periods_are_read_in_their_order(
    question: str, periods: list[dict[str, Any]]
):
    assert periods_of(question) == periods


@pytest.mark.parametrize(
    "question",
    [
        # Begins or ends somewhere else than the period in it.
        "Средний сахар с ноября",
        "Средний сахар начиная с ноября",
        "Средний сахар с 5 ноября",
        "Средний сахар с прошлой недели",
        "Средний сахар с 2025 года",
        "Средний сахар с вчера",
        "Средний сахар до вчера",
        "Средний сахар по вчера",
        "Средний сахар до отпуска",
        "Average since November",
        "Average since November 5",
        "Average since yesterday",
        "Average until November",
        "Average up to yesterday",
        "Average to November",
        "Average before November",
        "Average from October to November",
        "Средний сахар с октября по ноябрь",
        "Средний сахар октябрь-ноябрь",
        # Only a part of it.
        "Средний сахар в первой половине ноября",
        "Средний сахар в начале месяца",
        "Средний сахар в конце прошлой недели",
        "Средний сахар в середине прошлого месяца",
        "Средний сахар за первые 10 дней ноября",
        "Средний сахар за последние 7 дней ноября",
        "Средний сахар за каждый день ноября",
        "Average in the first week of November",
        "Average for the last 7 days of November",
        "Average in the last 2 weeks in November",
        "Average for mid-November",
        "Average in early November",
        "Average for last week of last month",
        "Weekly average in November",
        # Without some of it.
        "Средний сахар кроме ноября",
        "Средний сахар за ноябрь без последней недели",
        "Average excluding November",
        "Average for November without yesterday",
        "Не за ноябрь, а за октябрь: какой средний?",
        # Another one.
        "Средний сахар в позапрошлом месяце",
        "Средний сахар позавчера",
        "Средний сахар две недели назад",
        "Average two weeks ago",
        "Average the day before yesterday",
        "Average for the last November",
        "Ноябрь прошлого года: средний сахар?",
        "Average in November last year",
        "Average in November, last year",
        "Compare last week and this one",
        "Средний сахар за прошлую неделю и за эту",
        "Compare November with the month before",
        "Average next month",
        # The one before the other period, and not before now.
        "Сравни ноябрь с предыдущим месяцем",
        "Compare November with the previous month",
        "Compare last week with the previous week",
        "Compare the last 7 days with the previous 7 days",
        # Compared with something that is not named.
        "Is my average higher than in November?",
        "Выше ли мой средний сахар, чем в ноябре?",
        "Средний сахар по сравнению с ноябрём",
        "Compare my average to November",
        "Compare my average with last week",
        # Not two periods, although "с" stands between them.
        "Средний сахар вчера с 5 по 12 ноября",
        # The days from one to the other, or only these two.
        "Compare my average between November 5 and November 12",
        # Only some of the days.
        "Which days was my average above 10?",
        # A year that may belong to both.
        "Average in October and November 2025",
        "Average in November 2024 and 2025",
        "Средний сахар в ноябре 2024 и 2025",
        # No period, although it sounds like one.
        "Средний сахар за неделю",
        "Средний сахар за 7 дней",
        "Средний сахар за полгода",
        "My average over 14 days",
        "Average over a year",
        "Average recently",
        "Средний сахар за последнюю пару недель",
        "Средний сахар за последнее время",
        "Средний сахар за последние 10 измерений",
        "Average for Q3",
        "Average on Christmas",
        "Average on 11/05",
        "Average on 2026-11-05",
        "Средний сахар 05.11",
        "MTD average",
        "Average since I started insulin",
        "Средний сахар с тех пор, как я заболел",
        "Average while I was in Spain",
        "Какой сейчас сахар?",
        "What is my current glucose?",
        "Какой был мой средний сахар в ноябре, пока за окном было темно?",
        # Years that do not fit together.
        "Average from 5 November 2023 to 12 November 2025",
        # Not about the data.
        "Should I take more insulin?",
        "Какая погода?",
        "¿Cuál es mi promedio?",
    ],
)
def test_nothing_is_guessed(question: str):
    with pytest.raises(NotUnderstoodError):
        read_question(question)


def test_parts_that_were_not_understood_are_named_together():
    with pytest.raises(NotUnderstoodError) as error:
        read_question("Средний сахар за полгода после отпуска, за полгода?")

    assert error.value.parts == ["за полгода после отпуска", "за полгода"]


def test_there_is_a_limit_for_periods():
    months = ["January", "February", "March", "April", "June"]

    question = f"Compare {' and '.join(months[:MAX_PERIODS])}"
    assert len(read_question(question).periods) == MAX_PERIODS == 4
    with pytest.raises(NotUnderstoodError):
        read_question(f"{question} and June")


@pytest.mark.parametrize(
    ("question", "lower", "upper"),
    [
        ("How long was I in range?", "3.9", "10.0"),
        ("How long was I above 8 in November?", "3.9", "8"),
        ("How long was I below 4.5 mmol/L?", "4.5", "10.0"),
        ("Сколько часов я был ниже 4,5 вчера?", "4.5", "10.0"),
        ("Сколько часов я был выше 10?", "3.9", "10"),
        ("Сколько часов сахар был больше, чем 12 ммоль/л?", "3.9", "12"),
        ("How long was I between 4 and 8 mmol/L last week?", "4", "8"),
        ("Сколько времени сахар был от 4 до 8 на прошлой неделе?", "4", "8"),
        ("Time in range 4-8 in November", "4", "8"),
        ("Время в диапазоне 4–8 ммоль/л", "4", "8"),
        ("How long was I below 4 or above 8?", "4", "8"),
        ("Was I above 8 in October and above 8 in November?", "3.9", "8"),
    ],
)
def test_limits_are_read(question: str, lower: str, upper: str):
    target_range = read_question(question).target_range

    assert target_range.lower_bound == Decimal(lower)
    assert target_range.upper_bound == Decimal(upper)


@pytest.mark.parametrize(
    "question",
    [
        # Probably mg/dL.
        "How long was I above 180?",
        "How long was I above 70%?",
        "Was I in range for more than 10 hours?",
        "Был ли я в диапазоне больше 10 часов?",
        "Compare the time above 8 and above 10",
        "How long was I above 8.555?",
    ],
)
def test_number_that_is_no_limit_is_not_understood(question: str):
    with pytest.raises(NotUnderstoodError):
        read_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "How long was I between 8 and 4 mmol/L?",
        # Not below the default of the other one.
        "How long was I below 10?",
        "Сколько часов я был выше 3,9?",
        "How long was I below 0?",
    ],
)
def test_limits_that_are_not_in_order_are_an_error(question: str):
    with pytest.raises(LimitsError):
        read_question(question)
