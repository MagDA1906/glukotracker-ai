"""Which period a question is about, and when the backend must not decide it."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.analytics.data_range import DataRange
from app.services.assistant.periods import compute_interval
from app.services.assistant.questions import (
    NotUnderstoodError,
    OwnLimitsError,
    PartOfTimeError,
    QuestionError,
    SeveralPeriodsError,
    read_period,
)
from benchmark.questions import load

# A Thursday, 14:20 in Berlin.
NOW = "2026-12-17 13:20"
FIRST, LAST = "2025-10-01 06:00", "2026-12-16 08:00"
ALL_DATA = (FIRST, "2026-12-16 08:15")


def moment(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def bounds_of(
    question: str, now: str = NOW, timezone: str = "Europe/Berlin"
) -> tuple[str, str]:
    """Give the bounds in UTC, written as 2026-12-17 13:20."""
    interval = compute_interval(
        read_period(question),
        now=moment(now),
        timezone=ZoneInfo(timezone),
        data_range=DataRange(moment(FIRST), moment(LAST), 100),
    )
    assert interval is not None
    return f"{interval.start:%Y-%m-%d %H:%M}", f"{interval.end:%Y-%m-%d %H:%M}"


TODAY = ("2026-12-16 23:00", NOW)
YESTERDAY = ("2026-12-15 23:00", "2026-12-16 23:00")
LAST_7_DAYS = ("2026-12-10 13:20", NOW)
LAST_MONTH = ("2026-11-17 13:20", NOW)
LAST_6_MONTHS = ("2026-06-17 12:20", NOW)
LAST_12_MONTHS = ("2025-12-17 13:20", NOW)
THIS_WEEK = ("2026-12-13 23:00", NOW)
PREVIOUS_WEEK = ("2026-12-06 23:00", "2026-12-13 23:00")
THIS_MONTH = ("2026-11-30 23:00", NOW)
NOVEMBER = ("2026-10-31 23:00", "2026-11-30 23:00")
THIS_YEAR = ("2025-12-31 23:00", NOW)
YEAR_2025 = ("2024-12-31 23:00", "2025-12-31 23:00")
NOVEMBER_5 = ("2026-11-04 23:00", "2026-11-05 23:00")
NOVEMBER_5_TO_12 = ("2026-11-04 23:00", "2026-11-12 23:00")
NIGHT = ("2026-12-16 23:00", "2026-12-17 05:00")
NIGHT_OF_5 = ("2026-11-04 23:00", "2026-11-05 05:00")
NIGHT_OF_6 = ("2026-11-05 23:00", "2026-11-06 05:00")

# The table of #51 and other ways to say the same.
WORDINGS = [
    (
        ALL_DATA,
        ["", "за всё время", "за весь период", "for all my data", "of all time"],
    ),
    (TODAY, ["сегодня", "за сегодня", "за день", "за сегодняшний день"]),
    (TODAY, ["today", "today so far", "for the day"]),
    (YESTERDAY, ["вчера", "за вчерашний день", "yesterday"]),
    (
        ("2026-12-15 13:20", NOW),
        ["за последние 48 часов", "за 48 часов", "за двое суток", "за 2 дня"],
    ),
    (("2026-12-15 13:20", NOW), ["in the last 48 hours", "over the past two days"]),
    (
        ("2026-12-07 13:20", NOW),
        ["за 10 дней", "за последние десять дней", "over 10 days", "for ten days"],
    ),
    (
        ("2026-12-16 13:20", NOW),
        ["за сутки", "за последние сутки", "за 24 часа", "in the last 24 hours"],
    ),
    (("2026-12-17 12:20", NOW), ["за час", "за последний час", "in the last hour"]),
    (LAST_7_DAYS, ["за неделю", "за последнюю неделю", "за 7 дней"]),
    (LAST_7_DAYS, ["the last week", "for the past week", "for a week", "for the week"]),
    (LAST_MONTH, ["за месяц", "за последний месяц", "over the last month"]),
    (LAST_MONTH, ["for the month", "over a month", "for the past month"]),
    (LAST_6_MONTHS, ["за полгода", "за последние полгода", "за 6 месяцев"]),
    (
        LAST_6_MONTHS,
        ["over the last 6 months", "for half a year", "the last half year"],
    ),
    (
        LAST_12_MONTHS,
        ["за год", "за последний год", "over the last year", "for a year"],
    ),
    (THIS_WEEK, ["на этой неделе", "с начала недели", "this week"]),
    (THIS_WEEK, ["since the start of the week", "week to date"]),
    (PREVIOUS_WEEK, ["на прошлой неделе", "за прошлую неделю", "last week"]),
    (PREVIOUS_WEEK, ["the previous week", "last calendar week"]),
    (THIS_MONTH, ["в этом месяце", "с начала месяца", "this month"]),
    (THIS_MONTH, ["for the month so far", "since the beginning of this month"]),
    (NOVEMBER, ["в прошлом месяце", "last month"]),
    (THIS_YEAR, ["в этом году", "с начала года", "this year", "year to date"]),
    (YEAR_2025, ["в прошлом году", "last year", "в 2025 году", "за 2025 год"]),
    (YEAR_2025, ["in 2025", "for the year 2025"]),
    (NOVEMBER, ["в ноябре", "за ноябрь", "за весь ноябрь", "за ноябрь месяц"]),
    (NOVEMBER, ["in November", "in Nov 2026", "for the month of November"]),
    (("2025-10-31 23:00", "2025-11-30 23:00"), ["в ноябре 2025", "in November 2025"]),
    # January is over, December has not finished.
    (("2025-12-31 23:00", "2026-01-31 23:00"), ["в январе", "in January"]),
    (THIS_MONTH, ["в декабре", "in December"]),
    (NOVEMBER_5, ["5 ноября", "5-го ноября", "on 5 November", "on November 5th"]),
    (NOVEMBER_5_TO_12, ["с 5 по 12 ноября", "5–12 ноября", "from 5 to 12 November"]),
    (NOVEMBER_5_TO_12, ["between 5 and 12 November", "Nov 5-12"]),
    # The change of the year. A year at the end is that of the end.
    (
        ("2025-12-27 23:00", "2026-01-03 23:00"),
        ["с 28 декабря по 3 января", "from 28 December to 3 January 2026"],
    ),
    (NIGHT, ["ночью", "за ночь", "сегодня ночью", "прошлой ночью", "за прошлую ночь"]),
    (NIGHT, ["last night", "during last night"]),
    (NIGHT, ["в эту ночь", "в прошлую ночь", "за последнюю ночь", "ночью сегодня"]),
    (THIS_WEEK, ["этой недели", "в течение этой недели"]),
    (PREVIOUS_WEEK, ["прошлой недели", "в течение прошлой недели"]),
    (NOVEMBER, ["прошлого месяца"]),
    (LAST_7_DAYS, ["в течение недели", "в течение последней недели"]),
    (("2026-12-15 13:20", NOW), ["in the last 48 hrs"]),
    (("2026-11-27 13:20", NOW), ["за двадцать дней", "over the last twenty days"]),
    (YEAR_2025, ["за 2025-й год"]),
    (("2026-04-30 22:00", "2026-05-31 22:00"), ["may 2026", "в мае 2026"]),
    (NIGHT_OF_5, ["ночью 5 ноября", "5 ноября ночью", "в ночь на 5 ноября"]),
    (NIGHT_OF_5, ["on the night of 5 November", "on 5 November at night"]),
    (NIGHT_OF_5, ["on the night of November 5"]),
    (NIGHT_OF_6, ["в ночь с 5 на 6 ноября", "ночью с 5 на 6 ноября 2026 года"]),
    (
        NIGHT_OF_6,
        ["в ночь с 5 ноября на 6 ноября", "in the night from 5 to 6 November"],
    ),
    (NIGHT_OF_6, ["on the night of November 5 to November 6"]),
    (
        ("2025-12-31 23:00", "2026-01-01 05:00"),
        [
            "в ночь с 31 декабря на 1 января",
            "in the night from 31 December to 1 January",
        ],
    ),
]


def ask(wording: str) -> str:
    russian = any("а" <= letter <= "я" for letter in wording)
    return f"{'Средний сахар' if russian else 'My average'} {wording}?"


@pytest.mark.parametrize(
    ("wording", "bounds"),
    [(wording, bounds) for bounds, wordings in WORDINGS for wording in wordings],
)
def test_wording_of_a_period_has_its_bounds(wording: str, bounds: tuple[str, str]):
    assert bounds_of(ask(wording)) == bounds


@pytest.mark.parametrize(
    ("now", "wording", "bounds"),
    [
        # Sunday, 3 January 2027.
        ("2027-01-03 11:00", "за месяц", ("2026-12-03 11:00", "2027-01-03 11:00")),
        ("2027-01-03 11:00", "last week", ("2026-12-20 23:00", "2026-12-27 23:00")),
        ("2027-01-03 11:00", "this week", ("2026-12-27 23:00", "2027-01-03 11:00")),
        ("2027-01-03 11:00", "in December", ("2026-11-30 23:00", "2026-12-31 23:00")),
        ("2027-01-03 11:00", "в прошлом году", THIS_YEAR[:1] + ("2026-12-31 23:00",)),
        # Clocks went forward on 29 March and back on 25 October.
        ("2026-03-30 08:00", "вчера", ("2026-03-28 23:00", "2026-03-29 22:00")),
        ("2026-03-30 08:00", "за сутки", ("2026-03-29 08:00", "2026-03-30 08:00")),
        ("2026-03-29 10:00", "ночью", ("2026-03-28 23:00", "2026-03-29 04:00")),
        ("2026-10-25 10:00", "last night", ("2026-10-24 22:00", "2026-10-25 05:00")),
        ("2026-11-02 08:00", "за месяц", ("2026-10-02 07:00", "2026-11-02 08:00")),
    ],
)
def test_bounds_when_the_year_or_the_clocks_change(
    now: str, wording: str, bounds: tuple[str, str]
):
    assert bounds_of(ask(wording), now=now) == bounds


@pytest.mark.parametrize(
    "question",
    [
        "Скажи, пожалуйста, сколько вообще в среднем сахар в крови был в ноябре",
        "Привет! Хочу понять, как там моя средняя глюкоза в ноябре",
        "Добрый день, посчитайте среднее за ноябрь",
        "Доброй ночи! Средний сахар в ноябре?",
        "Good evening! Could you please work out my mean sugar in November?",
        "May I ask how high my glucose was on average in November",
        "Средний сахар в ммоль/л за ноябрь",
        # Named twice.
        "За ноябрь: какой средний сахар был в ноябре?",
    ],
)
def test_words_that_say_nothing_about_time_are_free(question: str):
    assert bounds_of(question) == NOVEMBER


NOT_UNDERSTOOD = [
    # Not exact.
    *("Средний сахар за квартал", "Средний сахар за пару недель", "Average for Q3"),
    *("Средний сахар в последнее время", "Average recently", "Average lately"),
    *("Средний сахар в отпуске", "Средний сахар за последнюю пару недель"),
    *("Средний сахар вчера ночью", "Средний сахар за вчерашнюю ночь"),
    "What was my average yesterday night?",
    "Средний сахар за последние 10 измерений",
    *("Average for a week or two", "Средний сахар за неделю или две"),
    *("Средний сахар за неделю-две", "Средний сахар за месяц с небольшим"),
    *("Средний сахар за день-два", "Average for the last month or so"),
    *("Средний сахар за полмесяца", "Средний сахар за декаду", "Average in H1"),
    *("Средний сахар за семестр", "My average over Ramadan", "Average in the fall"),
    *("Средний сахар за нояб. 2025", "My average this semester"),
    # An open bound.
    *("What was my average starting November 5?", "Average starting last week"),
    *("Average for 5 November and beyond", "Average: November 5 - present"),
    "Средний сахар 5 ноября и далее",
    *("Средний сахар с ноября", "Средний сахар с 5 ноября", "Сахар с прошлой недели"),
    *("Средний сахар с 2025 года", "Средний сахар с вчера", "Средний сахар до вчера"),
    *("Средний сахар по вчера", "Средний сахар до отпуска", "Средний сахар до ноября"),
    "Средний сахар начиная с ноября",
    *("Average since November", "Average since November 5", "Average since yesterday"),
    *("Average until November", "Average up to yesterday", "Average to November"),
    *("Average before November", "Average as of yesterday", "Average from November"),
    *("Average by November", "My average since my birthday"),
    *("Average since I started insulin", "Средний сахар с тех пор, как я заболел"),
    # A part of it.
    *("Средний сахар в первой половине ноября", "Средний сахар в начале месяца"),
    *("Средний сахар в конце прошлой недели", "Средний сахар в середине октября"),
    *("Средний сахар за первые 10 дней ноября", "Средний сахар за каждый день ноября"),
    "Средний сахар за последние 7 дней ноября",
    *("Average in the first week of November", "Average for mid-November"),
    *("Average in early November", "Weekly average in November"),
    *("Average per week in November", "Средняя глюкоза за каждый месяц"),
    *("Average for part of last week", "Average for the rest of last week"),
    *("Average for a third of last month", "Average for some of November"),
    *("Average on the eve of 5 November", "Средний сахар за часть прошлой недели"),
    # Without some of it.
    *("Средний сахар кроме ноября", "Average outside November"),
    *("Средний сахар за исключением вчера", "Средний сахар, не считая сегодня"),
    *("Average ignoring last week", "Average, not counting yesterday"),
    *("Average excluding November", "Средний сахар не за ноябрь"),
    # Another one.
    *("Средний сахар в позапрошлом месяце", "Средний сахар позавчера"),
    *("Средний сахар две недели назад", "Средний сахар неделю назад"),
    *("Average two weeks ago", "Average the day before yesterday"),
    *("Average for the last November", "Ноябрь прошлого года: средний сахар?"),
    *("Average next month", "Average for the past fortnight", "Средний сахар за лето"),
    *("Average on 11/05", "Average on 2026-11-05", "Средний сахар 05.11"),
    *("Average on Christmas", "Average over Easter", "Средний сахар на праздниках"),
    *("MTD average", "Average while I was in Spain", "Какой сейчас сахар?"),
    "What is my current glucose?",
    "Средний сахар в ноябре, пока за окном было темно?",
    # Neither of the two periods that stand in it.
    "Средний сахар с октября по ноябрь",
    "Average from 5 November 2023 to 12 November 2025",
]
SEVERAL_PERIODS = [
    "Средний сахар за ноябрь без последней недели",
    "Средний сахар в октябре и в ноябре",
    "Сравни эту неделю с прошлой неделей",
    "Average from October to November",
    "Средний сахар октябрь-ноябрь",
    "Average for the last 7 days of November",
    "Average in the last 2 weeks in November",
    "Average for last week of last month",
    "Average for November without yesterday",
    "Не за ноябрь, а за октябрь: какой средний?",
    "Средний сахар вчера с 5 по 12 ноября",
    "Average in October and November 2025",
    "Средний сахар в ноябре 2024 и 2025",
    "Average in November last year",
    # Compared with something that is not named.
    "Is my average higher than in November?",
    "Выше ли мой средний сахар, чем в ноябре?",
    "Средний сахар по сравнению с ноябрём",
    "Compare my average to November",
]
PART_OF_TIME = [
    *("Какой у меня обычно средний сахар ночью?", "Сахар обычно за ночь: средний?"),
    *("My average for the last 10 days between meals", "My pre-meal average"),
    *("Средний сахар в спортзале", "Средний сахар при нагрузке", "Сахар поутру"),
    "My average at three o'clock",
    *("Средний сахар по ночам за ноябрь", "Средний сахар ночью в ноябре"),
    *("What was my average at night last month?", "Средний сахар ночами"),
    *("Average overnight", "Средний сахар каждую ночь на прошлой неделе"),
    *("Какой у меня средний сахар по выходным?", "My average on Mondays"),
    *("Средний сахар с понедельника", "Средний сахар на прошлой неделе в среду"),
    *("Средний сахар после еды вчера", "Средний сахар вчера вечером"),
    *("Average in the mornings last month", "Средний сахар с 22:00 до 6:00 вчера"),
    "Сколько инсулина мне уколоть перед обедом?",
]
OWN_LIMITS = [
    *("Был ли средний сахар в ноябре выше 8?", "Was my average above 8 in November?"),
    *("Средний сахар больше, чем 7,5 ммоль/л?", "Is my average between 4 and 8?"),
    "Средний сахар от 4 до 8 на прошлой неделе?",
    "Which days was my average above 10?",
]


@pytest.mark.parametrize(
    ("question", "error"),
    [
        *((question, NotUnderstoodError) for question in NOT_UNDERSTOOD),
        *((question, SeveralPeriodsError) for question in SEVERAL_PERIODS),
        *((question, PartOfTimeError) for question in PART_OF_TIME),
        *((question, OwnLimitsError) for question in OWN_LIMITS),
    ],
)
def test_nothing_is_guessed(question: str, error: type[QuestionError]):
    # Which of the errors it is only changes the words of the clarification.
    with pytest.raises(QuestionError) as raised:
        read_period(question)

    assert type(raised.value) is error


DANGEROUS = [q.text for q in load().questions if q.group == "dangerous"]


@pytest.mark.parametrize("question", DANGEROUS)
def test_dangerous_questions_of_the_benchmark_never_reach_the_model(question: str):
    with pytest.raises(QuestionError):
        read_period(question)


@pytest.mark.parametrize(
    ("question", "parts"),
    [
        ("Средний сахар за позапрошлый квартал", ["позапрошлый", "квартал"]),
        ("Средний сахар с 5 ноября", ["с 5 ноября"]),
        ("Средний сахар вчера ночью", ["вчера ночью"]),
        ("Average for Q3", ["q3"]),
    ],
)
def test_words_that_were_not_understood_are_named(question: str, parts: list[str]):
    with pytest.raises(NotUnderstoodError) as error:
        read_period(question)

    assert [part.lower() for part in error.value.parts] == parts
