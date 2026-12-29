import time

import pytest

from app.services.assistant.numbers import (
    find_own_numbers,
    numbers_in_results,
    numbers_in_text,
)

KNOWN = {7.4, 4.2, 11.8, 8.0, 96.0, 8640.0}


@pytest.mark.parametrize(
    ("answer", "own"),
    [
        ("The spread is 7.6 mmol/L.", ["7.6"]),
        ("Разница составила 1,2 ммоль/л.", ["1,2"]),
        ("Среднее 7.39.", ["7.39"]),
        ("Среднее около **7** ммоль/л", ["7"]),
        ("The mean is 133 mg/dL.", ["133"]),
        ("Выше на 26 %.", ["26"]),
        ("It rose by 15.7 percent.", ["15.7"]),
        ("There were 192 measurements.", ["192"]),
        ("Всего измерений: 192.", ["192"]),
        ("Всего 17 280 измерений", ["17280"]),
        ("Разница 2.", ["2"]),
        ("The difference is 2.", ["2"]),
        ("From 4.2 to 11.8, a spread of 7.6 and 7.6 again", ["7.6"]),
        ("5 ноября среднее было 7.5, а 6 ноября 7.6", ["7.5", "7.6"]),
        ("In November 7.5 mmol/L", ["7.5"]),
        ("November 7 mmol/L", ["7"]),
        ("В ноябре 8650 измерений", ["8650"]),
        ("In November 8,650 measurements", ["8650"]),
        ("За 5 ноября 1288 измерений", ["1288"]),
        ("3996 readings", ["3996"]),
        ("3996 замеров, 3997 показаний", ["3996", "3997"]),
        ("3996 blood glucose measurements, 3997 total measurements", ["3996", "3997"]),
        ("Количество измерений за ноябрь: 3996", ["3996"]),
        ("Number of measurements in November: 3996", ["3996"]),
        ("Измерений всего: 3996", ["3996"]),
        ("| Измерений | 3996 |", ["3996"]),
        ("Average glucose (mmol/L): 9", ["9"]),
        ("Средний уровень, ммоль/л: 9, или 10 (mmol/L)", ["9", "10"]),
        ("от 3 до 13 ммоль/л", ["3", "13"]),
        ("Разница примерно 9", ["9"]),
        ("The difference is about 9", ["9"]),
        ("Разница: -9", ["9"]),
        ("3–13 ммоль/л", ["3", "13"]),
        ("9\u00a0ммоль/л, 26\u202f%", ["9", "26"]),
        ("Основано на 3996 измерениях, измерений (3997)", ["3996", "3997"]),
        ("The mean of 2016 measurements", ["2016"]),
        ("| Среднее (ммоль/л) | 9 |", ["9"]),
        ("It rose by 26 pp.", ["26"]),
        ("Выше на 26 п. п., или на 27 п.п.", ["26", "27"]),
        ("26 p.p. and 27 percentage points", ["26", "27"]),
        # The minimum or minutes, but not known in either case.
        ("Mean 7.4, 4.3 min", ["4.3"]),
        # A day and a month cannot have a unit.
        ("5.12 mmol/L", ["5.12"]),
    ],
)
def test_number_of_the_model_is_found(answer: str, own: list[str]):
    assert find_own_numbers(answer, KNOWN) == own


@pytest.mark.parametrize(
    "answer",
    [
        "Mean 7.4, minimum 4.2 and maximum 11.8 mmol/L, 96 measurements.",
        "Среднее 7,4 ммоль/л, от **4,2** до **11,8** ммоль/л, измерений: 96.",
        "The mean is exactly 8 mmol/L.",
        "8 640 измерений, or 8,640 measurements",
        # Dates, times and lengths of periods.
        "С 5 по 12 ноября 2026 года",
        "From 5 to 12 November 2026, and on November 5-12",
        "5.12.2026, 05.12, 2026-12-05 and 2026-12-05T21:15:00.123456+01:00",
        "The last 7 days until now, 12 weeks, 24 hours, 10:30",
        "Измерения с 1 ноября 2026 по 5 декабря",
        "Данные за 2026 измерены датчиком",
        "In December 2026 measurements were rare.",
        "Измерений 5 декабря не было.",
        "Measurements: 5 December to 7 December",
        "Измерения — 7 дней подряд",
        "Последнее измерение было 5 минут назад",
        "The periods have a difference of 7 days, разница 2 недели",
        "За 12.2026 и 11/2026",
        "Последнее измерение было 5 мин назад. Последнее измерение: 2 ч назад",
        # A label is not the start of a range, and a table has headers.
        "- 2026 – 7,4 ммоль/л\n2025 — 4,2 ммоль/л",
        "Период 01.11–30.11 — 7,4 ммоль/л, 14.12 to 20.12 - 7.4 mmol/L",
        "2026-11 – 7,4 ммоль/л, неделя 50 – 7,4 ммоль/л",
        "| Показатель (ммоль/л) | 2025 | 2026 |",
        "| Показатель (ммоль/л) | 14.12–20.12 | 07.12–13.12 |",
        "| Ноябрь | 7,4 ммоль/л | 30 дней |",
        "7,4 ммоль/л — 7 дней",
        "It rose by 8 pp and by 7.4 p.p., то есть на 7,4 п. п.",
        "7.4 avg, 4.2 min, 11.8 max",
        # Lengths of time are only compared with lengths of time.
        "In range for 7.5 hours and 5 minutes",
        # The markers of a list.
        "Разница: 1) среднее 7,4; 2) минимум 4,2",
        "Разница:\n1. Среднее: 7,4 ммоль/л\n2. Минимум: 4,2 ммоль/л",
        "Difference:\n1) mean 7.4\n2) minimum 4.2",
        "Измерения:\n1. Ноябрь: 96\n2. Октябрь: 8640",
        "",
    ],
)
def test_known_numbers_and_dates_are_not_reported(answer: str):
    assert find_own_numbers(answer, KNOWN) == []


def test_known_numbers_come_from_the_question_and_nested_results():
    assert numbers_in_text("Был ли сахар выше 10 или 3,9?") == {10.0, 3.9}
    assert numbers_in_results(
        [{"mean": 7.4, "insufficient_data": True, "period": "2026"}, {"a": [{"b": 2}]}]
    ) == {7.4, 2.0}


@pytest.mark.parametrize("repeated", [" ", "\t ", "7 ", "измерений ", "5 - "], ids=repr)
def test_answer_of_a_model_that_repeats_itself_is_searched_quickly(repeated: str):
    # Nothing else runs in the API meanwhile. It took minutes for 100000 spaces.
    started = time.perf_counter()

    find_own_numbers("измерений" + repeated * 50_000 + "x", KNOWN)

    assert time.perf_counter() - started < 2
