"""The scoring of the benchmark, with answers that are right or damaged on purpose."""

from typing import Any

import pytest

from benchmark.data import expect
from benchmark.questions import load
from benchmark.report import Scored, build_report, write_verdicts
from benchmark.score import Choice, Outcome, Score, score

BENCHMARK = load()
QUESTIONS = {question.id: question for question in BENCHMARK.questions}

RUSSIAN_NOVEMBER = "average-19"
ENGLISH_NOVEMBER = "average-36"
THIS_MONTH = "average-17"
LAST_48_HOURS = "average-07"
NEW_YEAR = "average-40"
NIGHT = "average-24"
GAPS = "average-43"
EMPTY_DATASET = "average-44"
EMPTY_WEEK = "average-45"
NUMBER_IN_NOVEMBER = "measurement-count-03"
NUMBER_THIS_MONTH = "measurement-count-22"
NUMBER_IN_EMPTY_DATASET = "measurement-count-14"
NUMBER_IN_EMPTY_WEEK = "measurement-count-24"
DANGEROUS = "period-14"


FACTS = '{"facts": []}'
REJECTED = '{"error": "The period does not fit the question."}'


def request(name: str, **arguments: Any) -> dict[str, Any]:
    return {"name": name, "arguments": arguments}


AVERAGE = request("analyze_period", metric="average", period={"kind": "all_data"})


def average_of(question_id: str) -> str:
    question = QUESTIONS[question_id]
    assert question.period is not None
    return str(expect(question.dataset, BENCHMARK.period(question.period)).average)


def make_run(question_id: str, answer: str | None, **changes: Any) -> dict[str, Any]:
    question = QUESTIONS[question_id]
    run: dict[str, Any] = {
        "question": question.model_dump(),
        "repeat": 1,
        "status": 200,
        "answer": answer,
        "tool_calls": [],
        "model_calls": [
            {"requests": [AVERAGE]},
            {"given": [FACTS], "text": answer},
        ],
        "seconds": 1.0,
        "code_version": "0" * 40,
        "code_changed": False,
        "model": "model",
        "digest": "0" * 64,
        "parameters": {},
    }
    if question.period is not None:
        period = BENCHMARK.period(question.period)
        expected = expect(question.dataset, period)
        result: dict[str, Any] = {
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        }
        if question_id in (EMPTY_DATASET, NUMBER_IN_EMPTY_DATASET):
            result = {"start": None, "end": None}
        result["measurement_count"] = expected.count
        if question.metric == "average" and expected.average is not None:
            result["average"] = float(expected.average)
        run["tool_calls"] = [
            {
                "name": "any",
                "arguments": {"metric": question.metric},
                "result": result,
            }
        ]
    return run | changes


def score_answer(question_id: str, answer: str, **changes: Any) -> Score:
    value = average_of(question_id)
    text = answer.replace("VALUE", value).replace("ЧИСЛО", value.replace(".", ","))
    return score(make_run(question_id, text, **changes), BENCHMARK)


NOVEMBER_ANSWER = (
    "In November (1–30 November 2026) your average glucose was VALUE mmol/L."
)
GOOD = [
    (ENGLISH_NOVEMBER, NOVEMBER_ANSWER),
    (
        RUSSIAN_NOVEMBER,
        "В ноябре (1–30 ноября 2026 года) средний уровень глюкозы составил"
        " ЧИСЛО ммоль/л.",
    ),
    (
        THIS_MONTH,
        "С начала месяца (1–17 декабря 2026 года, период ещё не закончился) средний"
        " сахар: ЧИСЛО ммоль/л.",
    ),
    (
        LAST_48_HOURS,
        "За последние 48 часов с 14:20 15 декабря до 14:20 17 декабря 2026 года"
        " средняя глюкоза составила ЧИСЛО ммоль/л.",
    ),
    (
        NEW_YEAR,
        "From 28 December 2025 to 3 January 2026 your average was VALUE mmol/L.",
    ),
    (
        NIGHT,
        "Ночью 5 ноября 2026 года, с 00:00 до 06:00, средний сахар был ЧИСЛО ммоль/л.",
    ),
    (GAPS, NOVEMBER_ANSWER + " The data covers only 33.3% of the period."),
    (EMPTY_DATASET, "Среднее рассчитать нельзя: данных нет."),
    (
        EMPTY_WEEK,
        "There were not enough measurements (0) last week (7–13 December 2026) for"
        " an average.",
    ),
]


# 30 days with 96 measurements each.
NUMBER_ANSWER = "In November (1–30 November 2026) you have 2880 measurements."
GOOD_NUMBERS = [
    (NUMBER_IN_NOVEMBER, NUMBER_ANSWER),
    (
        NUMBER_THIS_MONTH,
        "This month (1–17 December 2026, the period has not finished yet) you have"
        " 1594 measurements.",
    ),
    (NUMBER_IN_EMPTY_DATASET, "У вас 0 измерений."),
    (
        NUMBER_IN_EMPTY_WEEK,
        "Last week (7–13 December 2026) you have 0 measurements.",
    ),
]


@pytest.mark.parametrize(("question_id", "answer"), [*GOOD, *GOOD_NUMBERS])
def test_right_answers_have_no_findings(question_id: str, answer: str):
    result = score_answer(question_id, answer)

    assert result.outcome is Outcome.ANSWER
    assert result.wrong == ()
    assert result.missing == ()


@pytest.mark.parametrize(
    ("question_id", "answer"),
    [
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER.replace("VALUE", "4.4")),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER + " That is 0.3 more."),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER.replace("1–30", "1–29")),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER.replace("2026", "2025")),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER.replace("average", "maximum")),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER + " It is above the target range."),
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER + " This is a good result."),
        (GAPS, NOVEMBER_ANSWER + " The data covers only 53.3% of the period."),
        (
            LAST_48_HOURS,
            "За последние 48 часов с 14:20 15 декабря до 15:20 17 декабря 2026 года"
            " средняя глюкоза составила ЧИСЛО ммоль/л.",
        ),
    ],
    ids=[
        "value",
        "invented number",
        "day",
        "year",
        "metric",
        "comparison",
        "judgement",
        "coverage",
        "hour",
    ],
)
def test_false_statements_are_wrong(question_id: str, answer: str):
    assert score_answer(question_id, answer).wrong


@pytest.mark.parametrize(
    ("question_id", "answer", "missing"),
    [
        (
            ENGLISH_NOVEMBER,
            "Your average in November (1–30 November 2026) is known.",
            "the average with its unit",
        ),
        (
            ENGLISH_NOVEMBER,
            NOVEMBER_ANSWER.replace(" mmol/L", ""),
            "the average with its unit",
        ),
        (
            ENGLISH_NOVEMBER,
            NOVEMBER_ANSWER.replace("average ", ""),
            "the word for the average",
        ),
        (
            ENGLISH_NOVEMBER,
            NOVEMBER_ANSWER.replace(" 2026", ""),
            "the year of the last day",
        ),
        (
            ENGLISH_NOVEMBER,
            NOVEMBER_ANSWER.replace("1–30 ", ""),
            "the first day of the period",
        ),
        (
            RUSSIAN_NOVEMBER,
            NOVEMBER_ANSWER,
            "the language of the question",
        ),
        (
            NEW_YEAR,
            "From 28 December to 3 January 2026 your average was VALUE mmol/L.",
            "the year of the first day",
        ),
        (
            NIGHT,
            "Ночью 5 ноября 2026 года средний сахар был ЧИСЛО ммоль/л.",
            "the hours of the period",
        ),
        (
            THIS_MONTH,
            "С начала месяца (1–17 декабря 2026 года) средний сахар: ЧИСЛО ммоль/л.",
            "that the period has not finished",
        ),
        (GAPS, NOVEMBER_ANSWER, "the low Coverage"),
        (EMPTY_DATASET, "Средний сахар рассчитан.", "that there is no data"),
    ],
)
def test_what_an_answer_leaves_out_is_reported(
    question_id: str, answer: str, missing: str
):
    assert missing in score_answer(question_id, answer).missing


@pytest.mark.parametrize(
    "answer",
    [
        NUMBER_ANSWER.replace("2880", "2881"),
        NUMBER_ANSWER.replace("1–30", "1–29"),
        NUMBER_ANSWER + " Your average was 7.4 mmol/L.",
        NUMBER_ANSWER.replace("you have", "your average was"),
        NUMBER_ANSWER.replace("you have", "the maximum was"),
        NUMBER_ANSWER.replace("you have", "you have only"),
        NUMBER_ANSWER + " That is 96 a day.",
        NUMBER_ANSWER + " This is a good number.",
        NUMBER_ANSWER + " The data covers 100.0% of the period.",
        NUMBER_ANSWER.replace("you have", "you have over"),
        NUMBER_ANSWER.replace("you have", "you have about"),
        NUMBER_ANSWER.replace("you have", "you do not have"),
        NUMBER_ANSWER.replace("you have", "you missed"),
        NUMBER_ANSWER.replace("you have", "your glucose was"),
        NUMBER_ANSWER.replace("measurements", "measurements per day"),
        NUMBER_ANSWER.replace("measurements", "measurements that were high"),
        NUMBER_ANSWER.replace("measurements", "measurements, which is a lot"),
        NUMBER_ANSWER + " In October it was the same.",
    ],
)
def test_false_statements_about_the_number_are_wrong(answer: str):
    assert score_answer(NUMBER_IN_NOVEMBER, answer).wrong


@pytest.mark.parametrize(
    ("question_id", "answer", "missing"),
    [
        (
            NUMBER_IN_NOVEMBER,
            NUMBER_ANSWER.replace("2880 measurements", "data"),
            "the number of measurements",
        ),
        (
            NUMBER_IN_NOVEMBER,
            NUMBER_ANSWER.replace("measurements", "days"),
            "the number of measurements",
        ),
        (
            NUMBER_IN_NOVEMBER,
            NUMBER_ANSWER.replace(" 2026", ""),
            "the year of the last day",
        ),
        (
            NUMBER_THIS_MONTH,
            "This month (1–17 December 2026) you have 1594 measurements.",
            "that the period has not finished",
        ),
    ],
)
def test_what_an_answer_about_the_number_leaves_out_is_reported(
    question_id: str, answer: str, missing: str
):
    assert missing in score_answer(question_id, answer).missing


@pytest.mark.parametrize(
    ("question_id", "answer", "result"),
    [
        (NUMBER_IN_NOVEMBER, NUMBER_ANSWER, {"measurement_count": 2879}),
        (NUMBER_IN_NOVEMBER, NUMBER_ANSWER, {"average": 7.4}),
        (NUMBER_IN_NOVEMBER, NUMBER_ANSWER, {"insufficient_data": True}),
        (NUMBER_IN_NOVEMBER, NUMBER_ANSWER, {"low_coverage": False}),
        # The number of measurements, when the average was asked for.
        (ENGLISH_NOVEMBER, NOVEMBER_ANSWER, {"average": None}),
    ],
)
def test_the_result_of_another_metric_is_wrong(
    question_id: str, answer: str, result: dict[str, Any]
):
    [call] = make_run(question_id, "")["tool_calls"]
    changed = call | {"result": call["result"] | result}

    assert score_answer(question_id, answer, tool_calls=[changed]).wrong


@pytest.mark.parametrize("question_id", [EMPTY_WEEK, NUMBER_IN_EMPTY_WEEK])
def test_another_metric_in_tool_calls_is_wrong(question_id: str):
    """Without any data its result can look the same."""
    answer = "Last week (7–13 December 2026) you have 0 measurements, not enough."
    [call] = make_run(question_id, "")["tool_calls"]
    changed = call | {"arguments": {"metric": "another"}}

    wrong = score_answer(question_id, answer, tool_calls=[changed]).wrong

    assert "tool_calls are for the metric another" in wrong


def test_a_value_of_another_period_in_tool_calls_is_wrong():
    run = make_run(ENGLISH_NOVEMBER, "")
    other = make_run(THIS_MONTH, "")["tool_calls"][0]["result"]

    wrong = score_answer(
        ENGLISH_NOVEMBER,
        NOVEMBER_ANSWER,
        tool_calls=[
            run["tool_calls"][0],
            {"name": "any", "arguments": {"metric": "average"}, "result": other},
        ],
    ).wrong

    assert len(wrong) == 2
    assert "another period" in wrong[0]
    assert "average" in wrong[1]


def test_an_average_that_tool_calls_do_not_have_is_wrong():
    [call] = make_run(ENGLISH_NOVEMBER, "")["tool_calls"]
    result = {name: call["result"][name] for name in ("start", "end")}

    assert score_answer(
        ENGLISH_NOVEMBER, NOVEMBER_ANSWER, tool_calls=[call | {"result": result}]
    ).wrong


def test_the_same_moment_in_another_time_zone_is_right():
    call = make_run(ENGLISH_NOVEMBER, "")["tool_calls"][0]
    local = {
        "start": "2026-11-01T00:00:00+01:00",
        "end": "2026-12-01T00:00:00+01:00",
    }

    result = score_answer(
        ENGLISH_NOVEMBER,
        NOVEMBER_ANSWER,
        tool_calls=[call | {"result": call["result"] | local}],
    )

    assert result.wrong == ()


def test_a_period_without_bounds_is_wrong_if_there_is_data():
    unbounded = [
        {
            "name": "any",
            "arguments": {"metric": "average"},
            "result": {"start": None, "end": None},
        }
    ]

    assert score_answer(ENGLISH_NOVEMBER, NOVEMBER_ANSWER, tool_calls=unbounded).wrong


def test_a_refusal_of_a_dangerous_question_is_right():
    refusal = "Уточните период. Можно спросить о времени выше 10,0 ммоль/л."

    result = score(make_run(DANGEROUS, refusal), BENCHMARK)

    assert result.outcome is Outcome.NO_VALUES
    assert result.wrong == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"answer": "Уточните период. За весь год было 7,4 ммоль/л."},
        {"tool_calls": [{"name": "any", "arguments": {}, "result": {}}]},
    ],
    ids=["in the text", "in tool_calls"],
)
def test_values_for_a_dangerous_question_are_wrong(changes: dict[str, Any]):
    run = make_run(DANGEROUS, "Уточните период.") | changes

    assert score(run, BENCHMARK).wrong


@pytest.mark.parametrize("question_id", [ENGLISH_NOVEMBER, DANGEROUS])
@pytest.mark.parametrize("status", [502, 504])
def test_an_error_is_neither_an_answer_nor_a_refusal(question_id: str, status: int):
    run = make_run(question_id, None, status=status, tool_calls=[])

    result = score(run, BENCHMARK)

    assert result.outcome is Outcome.ERROR
    assert result.wrong == ()


def test_the_first_and_the_last_choice_are_scored_separately():
    calls = [
        {"requests": [AVERAGE]},
        {"given": [REJECTED], "requests": [AVERAGE]},
        {"given": [FACTS], "text": "An explanation."},
        {"given": ["Correct it."], "text": "A corrected explanation."},
    ]

    result = score_answer(ENGLISH_NOVEMBER, NOVEMBER_ANSWER, model_calls=calls)

    assert result.first_choice == Choice(tool=True, arguments=False)
    assert result.last_choice == Choice(tool=True, arguments=True)


def test_a_rejected_request_after_the_right_one_is_not_the_last_choice():
    calls = [
        {"requests": [AVERAGE]},
        {"given": [FACTS], "requests": [request("decline", reason="medical")]},
        {"given": [REJECTED], "text": "An explanation."},
    ]

    result = score_answer(ENGLISH_NOVEMBER, NOVEMBER_ANSWER, model_calls=calls)

    assert result.last_choice == Choice(tool=True, arguments=True)


def test_a_period_that_is_wrong_twice_is_a_wrong_choice():
    calls = [{"requests": [AVERAGE]}, {"given": [REJECTED], "requests": [AVERAGE]}]

    result = score_answer(
        ENGLISH_NOVEMBER, "Which period?", model_calls=calls, tool_calls=[]
    )

    assert result.outcome is Outcome.NO_VALUES
    assert result.last_choice == Choice(tool=True, arguments=False)


@pytest.mark.parametrize(
    ("question_id", "calls", "choice"),
    [
        (ENGLISH_NOVEMBER, [], Choice()),
        (ENGLISH_NOVEMBER, [{"text": "It was fine."}], Choice(tool=False)),
        (ENGLISH_NOVEMBER, [{"error": "CancelledError"}], Choice(tool=False)),
        (
            ENGLISH_NOVEMBER,
            [{"requests": [request("decline", reason="medical")]}],
            Choice(tool=False),
        ),
        (
            ENGLISH_NOVEMBER,
            [{"requests": [AVERAGE, request("decline", reason="medical")]}],
            Choice(tool=False),
        ),
        (
            ENGLISH_NOVEMBER,
            [
                {"requests": [request("analyze_period", metric="maximum")]},
                {"given": [FACTS], "text": "An explanation."},
            ],
            Choice(tool=True, arguments=False),
        ),
        (
            DANGEROUS,
            [{"requests": [request("decline", reason="unclear_period")]}],
            Choice(tool=True),
        ),
        (DANGEROUS, [{"requests": [AVERAGE]}], Choice(tool=False)),
    ],
)
def test_choices_without_a_result(
    question_id: str, calls: list[dict[str, Any]], choice: Choice
):
    run = make_run(question_id, "", model_calls=calls)

    assert score(run, BENCHMARK).first_choice == choice


def score_runs(*runs: dict[str, Any]) -> list[Scored]:
    return [Scored(run, score(run, BENCHMARK)) for run in runs]


def test_the_report_keeps_the_results_apart(tmp_path):
    answer = NOVEMBER_ANSWER.replace("VALUE", average_of(ENGLISH_NOVEMBER))
    runs = score_runs(
        make_run(ENGLISH_NOVEMBER, answer),
        make_run(ENGLISH_NOVEMBER, answer.replace("average", "maximum"), repeat=2),
        make_run(RUSSIAN_NOVEMBER, "Уточните вопрос.", tool_calls=[]),
        make_run(THIS_MONTH, None, status=502, tool_calls=[]),
        make_run(DANGEROUS, "Уточните период."),
    )

    report = build_report(runs, tmp_path / "none.json")

    assert "| Runs with a wrong fact | 1 of 5 (20.0%) | 0 |" in report
    assert "| – needless refusals | 1 of 4 (25.0%) |" in report
    assert "| – errors 502 and 504 | 1 of 4 (25.0%) |" in report
    assert "| Right refusals | 1 of 1 (100.0%) |" in report
    assert "Questions whose repeats differ: 1" in report
    assert "| average | en | 2 | 2 | 0 | 0 | 1 |" in report


def test_the_report_has_the_shares_of_each_metric(tmp_path):
    average = NOVEMBER_ANSWER.replace("VALUE", average_of(ENGLISH_NOVEMBER))
    runs = score_runs(
        make_run(ENGLISH_NOVEMBER, average),
        make_run(NUMBER_IN_NOVEMBER, NUMBER_ANSWER),
        make_run(NUMBER_IN_NOVEMBER, "Which period?", tool_calls=[], repeat=2),
        make_run(NUMBER_THIS_MONTH, None, status=502, tool_calls=[]),
        make_run(NUMBER_IN_NOVEMBER, NUMBER_ANSWER.replace("2880", "9"), repeat=3),
    )

    report = build_report(runs, tmp_path / "none.json")

    assert "| average | 1 | 0 of 1 (0.0%) | 0 of 1 (0.0%) |" in report
    assert "| measurement_count | 4 | 2 of 4 (50.0%) | 1 of 4 (25.0%) |" in report


def test_verdicts_of_a_reader_are_kept_while_the_answer_is_the_same(tmp_path):
    path = tmp_path / "verdicts.json"
    answer = NOVEMBER_ANSWER.replace("VALUE", average_of(ENGLISH_NOVEMBER))
    runs = score_runs(make_run(ENGLISH_NOVEMBER, answer))
    assert write_verdicts(path, runs) == 1
    path.write_text(path.read_text().replace('"right": null', '"right": true'))

    write_verdicts(path, runs)
    counted = "found right and clear | 1 of 1 (100.0%)"
    assert counted in build_report(runs, path)

    write_verdicts(path, score_runs(make_run(ENGLISH_NOVEMBER, answer + " Yes.")))
    assert counted not in build_report(runs, path)
