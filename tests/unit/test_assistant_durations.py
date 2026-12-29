import time

import pytest

from app.services.assistant.durations import find_own_lengths, lengths_in_text

RESULT = ["51 h 5 min", "20 min", "24 h", "0 min", "7 h 30 min", "3 h", "45 min"]
KNOWN = {length for duration in RESULT for length in lengths_in_text(duration)}


@pytest.mark.parametrize(
    "answer",
    [
        "In range for 51 h 5 min.",
        "In range for 51 hours 5 minutes, below for 20 minutes.",
        "In range for 51 hours and 5 minutes",
        "In range for **51 h** **5 min**",
        "51h5m, 51h 5m, 51 hrs, 5 mins",
        "В диапазоне 51 час 5 минут, ниже 20 минут.",
        "В диапазоне 51 ч. 5 мин. Выше 0 мин.",
        "В диапазоне 51\u00a0час и 5\u00a0минут",
        "В течение 51 часа 5 минут",
        "24 hours 0 minutes",
        "A 24-hour day, 20-минутный перерыв",
        # A list, which could also be one length.
        "In, below and above the range: 24 h, 0 min and 51 h 5 min.",
        "В диапазоне, ниже и выше: 24 ч, 0 мин и 20 мин",
        "Above, below and in range: 3 h, 45 min and 24 h",
        "In range, above and below: 24 h, 3 h and 45 min",
        "In range, above and below: 24 ч, 3 ч и 45 мин",
        "In range 24 h. 20 min below.",
        "Above for 3 hours. 45 minutes below.",
        "In range:24 h;below:20 min,above:0 min",
        "| In range | 51 h 5 min |\n| Below | 20 min |",
        "In range for 24 h\n20 min below",
        # Whole days only are normally the length of a period.
        "The last 7 days, 2 weeks, 3 months, за 7 дней и 2 суток",
        "Over 7 days, 24 h",
        # Not lengths of time.
        "At 10:30 the value was 7.4 mmol/L, min 4.2",
        # The minimum, which is checked as a glucose value.
        "Mean 7.4 min 4.2 max 11.8, среднее 7,4 мин: 4,2",
        "7.4 avg, 4.2 min, 13.1 max; 4,2 мин., 13,1 макс.",
        "At 10:30 h",
        "5 measurements, 5 mmol/L, 5 частей, 5 минимумов, 5 months, 10 мая",
        "",
    ],
)
def test_length_of_a_result_is_accepted(answer: str):
    assert find_own_lengths(answer, KNOWN) == []


@pytest.mark.parametrize(
    ("answer", "own"),
    [
        # 3 h and 45 min are known, but not their sum.
        ("3 hours and 45 minutes", ["3 hours and 45 minutes"]),
        ("3 часа и 45 минут", ["3 часа и 45 минут"]),
        ("3 hours, 45 minutes.", ["3 hours, 45 minutes"]),
        ("3 ч. 45 мин.", ["3 ч. 45 мин"]),
        ("3 ч, 45 мин", ["3 ч, 45 мин"]),
        ("24 h and 20 min outside", ["24 h and 20 min"]),
        # Only a part of 51 h 5 min, or the same time converted.
        ("51 час", ["51 час"]),
        ("5 minutes", ["5 minutes"]),
        ("2 дня 3 часа 5 минут", ["2 дня 3 часа 5 минут"]),
        ("2 days, 3 hours and 5 minutes", ["3 hours and 5 minutes"]),
        ("2 days and 24 h", ["2 days and 24 h"]),
        ("3065 minutes", ["3065 minutes"]),
        ("3,065 minutes, 3 065 минут", ["3065 minutes", "3065 минут"]),
        ("about 50 hours", ["50 hours"]),
        ("50+ hours", ["50+ hours"]),
        ("50 full hours, 50 полных часов", ["50 full hours", "50 полных часов"]),
        ("1200 seconds", ["1200 seconds"]),
        ("3 h 45.5 min", ["3 h 45.5 min"]),
        ("1 week 24 h", ["1 week 24 h"]),
        ("51.1 hours, 51,1 часа", ["51.1 hours", "51,1 часа"]),
        ("51 h 5 min 30 s", ["51 h 5 min 30 s"]),
        ("1 h 440 min", ["1 h 440 min"]),
        ("0 hours", ["0 hours"]),
        ("51 h, 6 min", ["51 h, 6 min"]),
        ("24 h, 7 min and 20 min", ["24 h, 7 min"]),
        ("20–30 min", ["20–30 min"]),
        (
            "from 19 to 20 minutes, от 19 до 20 минут",
            ["19 to 20 minutes", "19 до 20 минут"],
        ),
        ("in 2016 h 5 min", ["2016 h 5 min"]),
        ("5 min and again 5 min", ["5 min"]),
        ("a 23-hour day", ["23-hour"]),
        ("12 ч в день", ["12 ч"]),
    ],
)
def test_length_of_the_model_is_found(answer: str, own: list[str]):
    assert find_own_lengths(answer, KNOWN) == own


def test_days_can_stand_before_a_length_if_they_are_the_period():
    answer = "За последние 7 дней 51 ч 5 мин в диапазоне."

    assert find_own_lengths(answer, KNOWN) == ["7 дней 51 ч 5 мин"]
    assert find_own_lengths(answer, KNOWN | lengths_in_text("за 7 дней?")) == []


def test_length_in_a_question_is_known_as_it_is_written():
    known = lengths_in_text("Was I above 10 for 2 hours 30 minutes, or 1,5 часа?")

    assert find_own_lengths("2 h 30 min and 1.5 h", known) == []
    assert find_own_lengths("2 h", known) == ["2 h"]
    assert find_own_lengths("150 min", known) == ["150 min"]
    # The limit is not a length.
    assert find_own_lengths("10 h", known) == ["10 h"]


@pytest.mark.parametrize("repeated", [" ", "7 ", "7", "5 h ", "5 h, ", "5 h 5 min "])
def test_answer_of_a_model_that_repeats_itself_is_searched_quickly(repeated: str):
    started = time.perf_counter()

    find_own_lengths("5 h" + repeated * 50_000 + "x", KNOWN)

    assert time.perf_counter() - started < 2
