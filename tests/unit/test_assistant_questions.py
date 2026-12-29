from decimal import Decimal
from typing import Any

import pytest

from app.services.assistant.questions import (
    MAX_PERIODS,
    LimitsError,
    NotUnderstoodError,
    UnclearValuesError,
    read_question,
)
from app.services.assistant.values import Unclear
from app.services.assistant.vocabulary import WORDS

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


def values_of(question: str) -> set[str]:
    values = read_question(question).asked.values
    return (
        set(values.statistics)
        | {f"{part} {unit}" for part, unit in values.time_in_range}
        | ({"data range"} if values.data_range else set())
    )


MEAN, MINIMUM, MAXIMUM = {"mean"}, {"minimum"}, {"maximum"}
COUNT, DATA_RANGE = {"measurement_count"}, {"data range"}
IN_PERCENTAGE, IN_DURATION = {"in_range percentage"}, {"in_range duration"}
BELOW_PERCENTAGE, BELOW_DURATION = {"below_range percentage"}, {"below_range duration"}
ABOVE_PERCENTAGE, ABOVE_DURATION = {"above_range percentage"}, {"above_range duration"}
OUTSIDE_PERCENTAGE = BELOW_PERCENTAGE | ABOVE_PERCENTAGE
# Of a question that names no value.
SUMMARY = MEAN | MINIMUM | MAXIMUM | IN_PERCENTAGE | BELOW_PERCENTAGE | ABOVE_PERCENTAGE
SHORT_SUMMARY = MEAN | IN_PERCENTAGE


# The questions of the benchmark (#39), without those that are declined.
BENCHMARK = [
    ("Какой у меня был средний сахар в ноябре?", [month(11)], MEAN),
    (
        "What percentage of the time was I in range in November?",
        [month(11)],
        IN_PERCENTAGE,
    ),
    (
        "Сколько часов я был ниже целевого диапазона в ноябре?",
        [month(11)],
        BELOW_DURATION,
    ),
    (
        "What were my lowest and highest glucose values in November?",
        [month(11)],
        MAXIMUM | MINIMUM,
    ),
    ("What was my average glucose last calendar week?", [named("previous_week")], MEAN),
    (
        "Сколько времени я был в целевом диапазоне на прошлой календарной неделе?",
        [named("previous_week")],
        IN_DURATION,
    ),
    (
        "How long was I above the target range last calendar week?",
        [named("previous_week")],
        ABOVE_DURATION,
    ),
    (
        "Какой был мой максимальный сахар на прошлой календарной неделе?",
        [named("previous_week")],
        MAXIMUM,
    ),
    ("Какой у меня средний сахар за последние 7 дней?", [last("days", 7)], MEAN),
    (
        "What was my time in range in the last 7 days, in percent?",
        [last("days", 7)],
        IN_PERCENTAGE,
    ),
    (
        "How many hours in the last 7 days was my glucose between 4 and 8 mmol/L?",
        [last("days", 7)],
        IN_DURATION,
    ),
    (
        "Сколько процентов времени я был вне целевого диапазона за последние 7 дней?",
        [last("days", 7)],
        ABOVE_PERCENTAGE | BELOW_PERCENTAGE,
    ),
    (
        "What has my average glucose been since the start of the month?",
        [named("this_month")],
        MEAN,
    ),
    (
        "Какой у меня процент времени в целевом диапазоне с начала месяца?",
        [named("this_month")],
        IN_PERCENTAGE,
    ),
    (
        "Какой самый высокий сахар у меня был с начала месяца?",
        [named("this_month")],
        MAXIMUM,
    ),
    (
        "How long have I been below the target range since the start of the month?",
        [named("this_month")],
        BELOW_DURATION,
    ),
    ("What period does my data cover?", [ALL_DATA], DATA_RANGE),
    (
        "Сравни процент времени в целевом диапазоне в ноябре и на прошлой"
        " календарной неделе.",
        [month(11), named("previous_week")],
        IN_PERCENTAGE,
    ),
    ("What was my average glucose yesterday?", [named("yesterday")], MEAN),
]


@pytest.mark.parametrize(("question", "periods", "values"), BENCHMARK)
def test_questions_of_the_benchmark_are_read(
    question: str, periods: list[dict[str, Any]], values: set[str]
):
    assert periods_of(question) == periods
    assert values_of(question) == values


@pytest.mark.parametrize(
    ("question", "periods", "values"),
    [
        # Without a period.
        ("Какой у меня средний сахар?", [ALL_DATA], MEAN),
        ("What is my time in range?", [ALL_DATA], IN_PERCENTAGE),
        ("Средний сахар за всё время", [ALL_DATA], MEAN),
        ("Average for all my data", [ALL_DATA], MEAN),
        ("За какой период у меня есть данные?", [ALL_DATA], DATA_RANGE),
        ("When does my data start?", [ALL_DATA], DATA_RANGE),
        ("How many measurements do I have?", [ALL_DATA], COUNT),
        ("May I ask for my average?", [ALL_DATA], MEAN),
        ("Good morning! What is my average?", [ALL_DATA], MEAN),
        # The current week, month and year.
        ("Какой средний сахар в этом месяце?", [named("this_month")], MEAN),
        ("Средний сахар с начала этого месяца", [named("this_month")], MEAN),
        ("Средний сахар за текущий месяц", [named("this_month")], MEAN),
        ("What is my average for the month so far?", [named("this_month")], MEAN),
        ("What is my average month to date?", [named("this_month")], MEAN),
        ("Average for the current month", [named("this_month")], MEAN),
        ("Средняя глюкоза с начала года", [named("this_year")], MEAN),
        (
            "Average glucose since the beginning of the year",
            [named("this_year")],
            MEAN,
        ),
        ("Время в диапазоне с начала недели", [named("this_week")], IN_PERCENTAGE),
        ("Time in range this week", [named("this_week")], IN_PERCENTAGE),
        ("Какой был сахар на этой неделе?", [named("this_week")], SUMMARY),
        # The calendar ones before them.
        ("Максимум за прошлый месяц", [named("previous_month")], MAXIMUM),
        ("What was my max last month?", [named("previous_month")], MAXIMUM),
        ("Средний сахар за предыдущий месяц", [named("previous_month")], MEAN),
        ("Average last year", [named("previous_year")], MEAN),
        ("Средний сахар в прошлом году", [named("previous_year")], MEAN),
        ("Last week's average", [named("previous_week")], MEAN),
        ("Average over the last calendar month", [named("previous_month")], MEAN),
        # Counted back from now.
        ("Средний сахар за последний месяц", [last("months", 1)], MEAN),
        ("Средний сахар за последнюю неделю", [last("weeks", 1)], MEAN),
        ("Average over the past week", [last("weeks", 1)], MEAN),
        ("Average over the last week", [last("weeks", 1)], MEAN),
        ("Average for the last year", [last("months", 12)], MEAN),
        ("Средний сахар за последние 2 года", [last("months", 24)], MEAN),
        ("Средний сахар за последние полгода", [last("months", 6)], MEAN),
        ("Средний сахар за последние сутки", [last("days", 1)], MEAN),
        ("Средний сахар за последние три месяца", [last("months", 3)], MEAN),
        ("Average for the last two weeks", [last("weeks", 2)], MEAN),
        ("TIR за последние 24 часа", [last("hours", 24)], IN_PERCENTAGE),
        ("Mean in the last 12 hours", [last("hours", 12)], MEAN),
        # Days.
        ("Сколько часов я был в диапазоне вчера?", [named("yesterday")], IN_DURATION),
        ("Какой средний сахар сегодня?", [named("today")], MEAN),
        ("Yesterday's maximum", [named("yesterday")], MAXIMUM),
        # Months and years.
        ("Покажи ноябрь", [month(11)], SUMMARY),
        ("А в ноябре?", [month(11)], SUMMARY),
        ("Сравни минимум и максимум в ноябре", [month(11)], MAXIMUM | MINIMUM),
        ("November average please", [month(11)], MEAN),
        ("Average in May", [month(5)], MEAN),
        ("Средний сахар в мае", [month(5)], MEAN),
        ("Average in November 2025", [month(11, 2025)], MEAN),
        ("Средний сахар в марте 2025 года", [month(3, 2025)], MEAN),
        ("Средний сахар за 2025 год", [{"period": "year", "year": 2025}], MEAN),
        ("What was my average in 2025?", [{"period": "year", "year": 2025}], MEAN),
        # Dates.
        ("Средний сахар с 5 по 12 ноября", [dates("11-05", "11-12")], MEAN),
        ("Средний сахар 5–12 ноября", [dates("11-05", "11-12")], MEAN),
        ("Average from 5 to 12 November", [dates("11-05", "11-12")], MEAN),
        ("Average for Nov 5-12", [dates("11-05", "11-12")], MEAN),
        ("Average from November 5 to November 12", [dates("11-05", "11-12")], MEAN),
        (
            "Average between November 5 and November 12",
            [dates("11-05", "11-12")],
            MEAN,
        ),
        ("Average on November 5th, 2025", [dates("11-05", "11-05", 2025)], MEAN),
        ("Какой был сахар 5 ноября?", [dates("11-05", "11-05")], SUMMARY),
        ("Среднее с 28 декабря по 3 января", [dates("12-28", "01-03")], MEAN),
        # The year belongs to the end.
        (
            "Среднее с 28 декабря по 3 января 2026 года",
            [dates("12-28", "01-03", 2025)],
            MEAN,
        ),
        (
            "Average from December 28, 2025 to January 3, 2026",
            [dates("12-28", "01-03", 2025)],
            MEAN,
        ),
        ("Average from 5 to 12 November 2025", [dates("11-05", "11-12", 2025)], MEAN),
        # Whether the day exists is checked later, with the year.
        ("Средний сахар 30 февраля", [dates("02-30", "02-30")], MEAN),
    ],
)
def test_period_and_values_are_read(
    question: str, periods: list[dict[str, Any]], values: set[str]
):
    assert periods_of(question) == periods
    assert values_of(question) == values


@pytest.mark.parametrize(
    ("question", "periods", "values"),
    [
        ("Сравни вчера и сегодня", [named("yesterday"), named("today")], SHORT_SUMMARY),
        (
            "Compare this month with last month",
            [named("this_month"), named("previous_month")],
            SHORT_SUMMARY,
        ),
        ("Сравни октябрь и ноябрь", [month(10), month(11)], SHORT_SUMMARY),
        ("Сравни ноябрь с октябрём", [month(11), month(10)], SHORT_SUMMARY),
        (
            "Был ли средний сахар в ноябре выше, чем в октябре?",
            [month(11), month(10)],
            MEAN,
        ),
        (
            "Средний сахар на этой неделе по сравнению с прошлой неделей",
            [named("this_week"), named("previous_week")],
            MEAN,
        ),
        (
            "Was my average higher in November than in October?",
            [month(11), month(10)],
            MEAN,
        ),
        (
            "Compare this month with the previous month",
            [named("this_month"), named("previous_month")],
            SHORT_SUMMARY,
        ),
        (
            "What is the difference between 5 November and 12 November?",
            [dates("11-05", "11-05"), dates("11-12", "11-12")],
            SHORT_SUMMARY,
        ),
        (
            "Как изменился средний сахар в декабре по сравнению с ноябрём?",
            [month(12), month(11)],
            MEAN,
        ),
        ("How did November compare to October?", [month(11), month(10)], SHORT_SUMMARY),
        (
            "Compare October 2025 and November 2025",
            [month(10, 2025), month(11, 2025)],
            SHORT_SUMMARY,
        ),
        (
            "Compare September, October and November",
            [month(9), month(10), month(11)],
            SHORT_SUMMARY,
        ),
        (
            "Compare 2024 and 2025",
            [{"period": "year", "year": 2024}, {"period": "year", "year": 2025}],
            SHORT_SUMMARY,
        ),
        (
            "Compare 5 November with 12 November",
            [dates("11-05", "11-05"), dates("11-12", "11-12")],
            SHORT_SUMMARY,
        ),
        # Named twice.
        (
            "Average in November and time in range in November",
            [month(11)],
            MEAN | IN_PERCENTAGE,
        ),
    ],
)
def test_all_periods_are_read_in_their_order_with_the_values(
    question: str, periods: list[dict[str, Any]], values: set[str]
):
    assert periods_of(question) == periods
    assert values_of(question) == values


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


@pytest.mark.parametrize(
    ("question", "values"),
    [
        # Several values, each named on its own.
        ("Средний сахар и время выше 8 в ноябре", MEAN | ABOVE_PERCENTAGE),
        ("My average, minimum and time above 8", MEAN | MINIMUM | ABOVE_PERCENTAGE),
        (
            "Средний сахар, минимум, максимум и процент времени в диапазоне",
            MEAN | MINIMUM | MAXIMUM | IN_PERCENTAGE,
        ),
        (
            "What was my average? How long was I in range?",
            MEAN | IN_DURATION,
        ),
        ("Lowest and average in November", MEAN | MINIMUM),
        ("Difference between my minimum and maximum", MINIMUM | MAXIMUM),
        # The parts of the time.
        (
            "How long was I above and below the range?",
            ABOVE_DURATION | BELOW_DURATION,
        ),
        (
            "Сколько часов я был выше или ниже диапазона вчера?",
            ABOVE_DURATION | BELOW_DURATION,
        ),
        (
            "What percentage was I in, above and below range?",
            IN_PERCENTAGE | ABOVE_PERCENTAGE | BELOW_PERCENTAGE,
        ),
        (
            "Сколько времени я был вне диапазона?",
            ABOVE_DURATION | BELOW_DURATION,
        ),
        ("Time below 4, in range and above 10", IN_PERCENTAGE | OUTSIDE_PERCENTAGE),
        ("Сколько часов ниже 4 и сколько выше 10?", ABOVE_DURATION | BELOW_DURATION),
        # The limits belong to the part before them.
        ("Сколько времени я был выше диапазона от 4 до 8?", ABOVE_DURATION),
        (
            "How long was I outside 4 to 8 mmol/L?",
            ABOVE_DURATION | BELOW_DURATION,
        ),
        ("Time in target", IN_PERCENTAGE),
        # Percentages or durations.
        ("How long was I in range, in percent?", IN_PERCENTAGE),
        ("Сколько времени в процентах я был в диапазоне?", IN_PERCENTAGE),
        (
            "How long was I in range, in hours and in percent?",
            IN_PERCENTAGE | IN_DURATION,
        ),
        (
            "How long and what percentage of the time was I in range?",
            IN_PERCENTAGE | IN_DURATION,
        ),
        ("How much of the time was I in range?", IN_PERCENTAGE),
        ("How often was I above 9.5?", ABOVE_PERCENTAGE),
        ("Was I below 4 yesterday?", BELOW_PERCENTAGE),
        # "Above" and "below" that compare periods.
        ("Был ли сахар в ноябре выше, чем в октябре?", SHORT_SUMMARY),
        ("Был ли я в ноябре чаще в диапазоне, чем в октябре?", IN_PERCENTAGE),
        ("How much less was I in range in May than in June?", IN_PERCENTAGE),
        # How low it was, and not how long it was low.
        ("How low did my glucose go yesterday?", MINIMUM),
        ("How high did it get yesterday?", MAXIMUM),
        ("How many glucose readings do I have this week?", COUNT),
        ("Сколько у меня измерений за этот год?", COUNT),
        ("Сколько вчера было измерений?", COUNT),
        ("When was my last measurement?", DATA_RANGE),
        ("Когда было моё последнее измерение?", DATA_RANGE),
        # Two of them behind one word.
        ("How high and how low did my glucose go yesterday?", MINIMUM | MAXIMUM),
        ("How low and high did it get yesterday?", MINIMUM | MAXIMUM),
        ("Самый высокий и низкий сахар вчера", MINIMUM | MAXIMUM),
        ("Самый низкий и самый высокий сахар вчера", MINIMUM | MAXIMUM),
        ("How long was I above target yesterday?", ABOVE_DURATION),
        ("What percentage was I above and below range in May?", OUTSIDE_PERCENTAGE),
        ("Does October or November have a higher mean?", MEAN),
        ("Average of my measurements in November", MEAN),
        ("What are my values?", SUMMARY),
        ("Is there any data for November?", SUMMARY),
    ],
)
def test_values_are_read(question: str, values: set[str]):
    assert values_of(question) == values


# "to" is only understood between periods.
NEUTRAL = """
    a an and any are at be been did do does for get give go got had has have hello
    hi i i'm i've in is it many me mmol mmol/l much my of on or please show spend
    spent tell thank thanks the there to was were what which with you а был была
    были было дай дайте есть здравствуйте и или какая какие каким какими каков
    какова какое какой какую ли ммоль ммоль/л мне мое моего моей мои мой моя мы
    насколько находилась находился пожалуйста покажи покажите привет провел провела
    самая самое самую самый скажи скажите сколько спасибо я
"""


@pytest.mark.parametrize(
    ("unclear", "questions"),
    [
        (
            Unclear.SHARE,
            [
                "Сколько процентов в ноябре?",
                "How long in November?",
                "Сколько часов в ноябре?",
                "Время в ноябре",
                "How often was I low?",
                "How many hours of data do I have?",
            ],
        ),
        (
            Unclear.RANGE,
            [
                "What was my glucose range in November?",
                "Какой у меня целевой диапазон?",
                "What is my target?",
            ],
        ),
        (
            Unclear.TOGETHER,
            [
                "Среднее за ноябрь было выше 8?",
                "Was my average in range?",
                "Was my average and maximum above 8?",
                "What was my average, and was it above 8?",
                "Был ли минимум ниже 4?",
                "What was my average time in range?",
                "On average, how long was I above 10?",
                "Средний процент времени в диапазоне",
                "Average for the time above 10",
                "Maximum time in range",
                "Was my highest average in October or in November?",
                "How many measurements were above 10?",
                "Сколько измерений было выше 10?",
                # Not every unit for every part.
                "What percent in range and how many hours below range yesterday?",
                "Сколько часов я был ниже диапазона и какой процент выше диапазона?",
                "Время вне диапазона ниже 4 вчера",
                "Time in range for the time above 10",
                # In general and one value.
                "Какой был сахар и время в диапазоне вчера?",
                "How was my glucose yesterday and how long was I in range?",
            ],
        ),
        (
            Unclear.LEVEL,
            [
                "Was my sugar high in November?",
                "Был ли сахар высоким?",
                "How high was my sugar?",
                "Was I above in November?",
                "Was I within in November?",
                "Was I above average yesterday?",
                "Is my average high?",
                # Next to a value that is named, it would be left out unnoticed.
                "Average, high and low yesterday",
                "How long was I in range and how long above?",
                "Time in range, time below and time above in November",
                "What percentage was I low, in range and high?",
                "Сколько времени я был в целевом диапазоне и сколько вне?",
                "Сколько времени сахар был высоким и сколько в диапазоне?",
                "How often was I low, and how often above 10?",
                "Время в диапазоне, выше и ниже за вчера",
                "Время в диапазоне и ниже в октябре и в ноябре",
                "Средний сахар, время в диапазоне и ниже за вчера",
                # One limit for both sides.
                "How long was I above or below 8?",
                "How long was I below or above 8?",
            ],
        ),
        (
            Unclear.COMPARISON,
            [
                "Was my sugar higher in November?",
                "How did my average change in November?",
                "Как изменился сахар в ноябре?",
                "Сравни мой сахар в ноябре",
                # Also with several values.
                "How did my average and maximum change in November?",
                "Как изменилось время вне диапазона в ноябре?",
                "Was my time out of range better in November?",
            ],
        ),
        (
            Unclear.MEASUREMENTS,
            [
                "Show my measurements in November",
                "What was my last measurement?",
                "How many were above 10?",
                "Сколько данных у меня в ноябре?",
                "Is there less data in November than in October?",
                "Does my data cover November?",
                # Time in Range is a share of the time.
                "Процент измерений выше 10",
                "What share of my measurements was in range?",
                "Какие измерения были выше 10 вчера?",
                "Which readings were above 10?",
                "Which values were above 10?",
                "When was my last measurement and what was it?",
            ],
        ),
        (
            Unclear.MOMENT,
            [
                "When was my glucose above 10 yesterday?",
                "When was my highest glucose yesterday?",
                "What time was my highest glucose yesterday?",
                "Когда был самый высокий сахар вчера?",
            ],
        ),
        (
            Unclear.DATA_RANGE,
            [
                "When was my first measurement in November?",
                "Which period had a higher average, October or November?",
            ],
        ),
        (
            Unclear.NOTHING,
            ["Hello", "Привет!", "Show it please", "What does my time in range mean?"],
        ),
    ],
    ids=lambda value: value.name if isinstance(value, Unclear) else "",
)
def test_values_that_are_not_clear_are_not_guessed(
    unclear: Unclear, questions: list[str]
):
    found = {}
    for question in questions:
        with pytest.raises(UnclearValuesError) as error:
            read_question(question)
        found[question] = error.value.unclear

    assert found == dict.fromkeys(questions, unclear)


def test_every_known_word_has_a_meaning_for_the_values_or_is_listed_here():
    """A word that hints at a value must not be ignored only because it is new."""
    without_meaning = set()
    for word in WORDS:
        try:
            read_question(word)
        except UnclearValuesError as error:
            if error.unclear is Unclear.NOTHING:
                without_meaning.add(word)
        except NotUnderstoodError:
            # "to" alone.
            without_meaning.add(word)

    assert without_meaning == set(NEUTRAL.split())
