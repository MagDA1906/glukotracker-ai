"""A question about the average of one period, from the choice to the answer."""

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.llm.provider import (
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)
from app.services.assistant.tools import DeclineReason
from tests.assistant import (
    analyze,
    ask,
    create_dataset,
    decline,
    error_given,
    explain,
    facts_given,
    measured,
    quoting,
    together,
)
from tests.llm import ScriptedProvider, UseNow, UseProvider

# A Thursday, 14:20 in Berlin.
NOW = "2026-12-17T13:20:00+00:00"
# The averages are 6.54 and 8.25.
OCTOBER = [
    (datetime(2026, 10, 10, hour, tzinfo=UTC), value)
    for hour, value in enumerate(["5.04", "6.04", "7.04", "8.04"])
]
NOVEMBER = [
    (datetime(2026, 11, 10, hour, tzinfo=UTC), value)
    for hour, value in enumerate(["5.00", "8.00", "9.00", "11.00"])
]
IN_NOVEMBER = analyze("month", month=11)


def every_15_minutes(
    start: datetime, hours: float, value: str
) -> list[tuple[datetime, str]]:
    return [
        (start + number * timedelta(minutes=15), value)
        for number in range(int(hours * 4))
    ]


@pytest.mark.anyio
async def test_average_comes_with_its_period_and_the_tool_that_ran(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    answer = (
        "In November ({period}) your average glucose was {average}. The data covers"
        " only {coverage} of the period."
    )
    use_provider(ScriptedProvider(IN_NOVEMBER, TextAnswer(answer)))

    response = await ask(
        client,
        dataset_id,
        question="So how high was my sugar in November, on average?",
        timezone="Europe/Berlin",
    )

    assert response.status_code == 200
    bounds = {
        "start": "2026-11-01T00:00:00+01:00",
        "end": "2026-12-01T00:00:00+01:00",
    }
    assert response.json() == {
        "answer": (
            "In November (1–30 November 2026) your average glucose was 8.3 mmol/L. The"
            " data covers only 0.1% of the period."
        ),
        "tool_calls": [
            {
                "name": "analyze_period",
                "arguments": {
                    "metric": "average",
                    "period": {"kind": "month", "month": 11},
                    **bounds,
                },
                "result": {
                    **bounds,
                    "first_day": "2026-11-01",
                    "last_day": "2026-11-30",
                    "timezone": "Europe/Berlin",
                    "measurement_count": 4,
                    # 8.25: a half is rounded up.
                    "average": 8.3,
                    # An hour of 720.
                    "coverage_percentage": 0.1,
                    "low_coverage": True,
                },
            }
        ],
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            "Средняя глюкоза прошлой ночью",
            "Период: с 00:00 до 06:00 17 декабря 2026 года. Средний уровень составил"
            " 6,0 ммоль/л.",
        ),
        (
            "What was my average last night?",
            "The period: from 00:00 to 06:00 on 17 December 2026. The average was 6.0"
            " mmol/L.",
        ),
    ],
)
async def test_average_of_a_night(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    answer: str,
):
    use_now(NOW)
    # From 00:00 to 06:00 in Berlin, with other values before and after it.
    night = datetime(2026, 12, 16, 23, tzinfo=UTC)
    dataset_id = await create_dataset(
        client,
        measured(
            *every_15_minutes(night - timedelta(hours=2), 2, "15"),
            *every_15_minutes(night, 6, "6"),
            *every_15_minutes(night + timedelta(hours=6), 2, "15"),
        ),
    )
    use_provider(ScriptedProvider(quoting(question, analyze("night")), explain))

    response = await ask(
        client, dataset_id, question=question, timezone="Europe/Berlin"
    )

    assert response.json()["answer"] == answer
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["arguments"]["period"] == {"kind": "night"}
    assert tool_call["result"]["coverage_percentage"] == 100.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("hours", "coverage", "low"), [(16.75, 69.8, True), (17, 70.8, False)]
)
async def test_only_low_coverage_is_mentioned(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    hours: float,
    coverage: float,
    low: bool,
):
    use_now(NOW)
    yesterday = datetime(2026, 12, 16, tzinfo=UTC)
    dataset_id = await create_dataset(
        client, measured(*every_15_minutes(yesterday, hours, "6"))
    )
    provider = use_provider(ScriptedProvider(analyze("yesterday"), explain))

    response = await ask(client, dataset_id, question="My average yesterday")

    [tool_call] = response.json()["tool_calls"]
    assert tool_call["result"]["coverage_percentage"] == coverage
    assert tool_call["result"]["low_coverage"] is low
    assert ("coverage" in facts_given(provider.calls[1][0])) is low
    assert (f"covers only {coverage}%" in response.json()["answer"]) is low


@pytest.mark.anyio
@pytest.mark.parametrize("count", [0, 1, 3])
async def test_too_few_measurements_give_no_average(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow, count: int
):
    use_now(NOW)
    now = datetime.fromisoformat(NOW)
    inside = [(now - timedelta(hours=hours), "5.55") for hours in range(1, count + 1)]
    # Neither of these lifts the count to 4.
    outside = [
        (now - timedelta(hours=24, minutes=5), "5.55"),
        (now + timedelta(hours=1), "5.55"),
    ]
    dataset_id = await create_dataset(client, measured(*inside, *outside))
    question = "Средний сахар за сутки"
    chosen = quoting(question, analyze("past_hours", n=24))
    provider = use_provider(ScriptedProvider(chosen, explain))

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    [tool_call] = response.json()["tool_calls"]
    # Equal dicts: the other fields are absent, not null.
    assert tool_call["result"] == {
        "start": "2026-12-16T13:20:00+00:00",
        "end": NOW,
        "first_day": "2026-12-16",
        "last_day": "2026-12-17",
        "timezone": "UTC",
        "measurement_count": count,
        "insufficient_data": True,
    }
    assert facts_given(provider.calls[1][0]).keys() == {"period", "too_few"}
    assert "слишком мало для расчёта" in response.json()["answer"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "period", "bound", "day"),
    [
        ("My average", "all_data", None, None),
        ("My average today", "today", "2026-12-15T00:00:00+00:00", "2026-12-15"),
    ],
)
async def test_period_without_any_duration_is_insufficient_data(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    period: str,
    bound: str | None,
    day: str | None,
):
    use_now("2026-12-15T00:00:00+00:00")
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(analyze(period), explain))

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    bounds = {"start": bound, "end": bound}
    assert response.json()["tool_calls"] == [
        {
            "name": "analyze_period",
            "arguments": {"metric": "average", "period": {"kind": period}, **bounds},
            "result": {
                **bounds,
                "first_day": day,
                "last_day": day,
                "timezone": "UTC",
                "measurement_count": 0,
                "insufficient_data": True,
            },
        }
    ]


@pytest.mark.anyio
async def test_time_that_does_not_exist_in_the_time_zone_is_given_in_utc(
    client: AsyncClient, use_provider: UseProvider
):
    # In New York this moment would be before the first year of the calendar.
    dataset_id = await create_dataset(
        client, [{"measured_at": "0001-01-01T00:00:00Z", "value": "5.40"}]
    )
    use_provider(ScriptedProvider(analyze(), explain))

    response = await ask(client, dataset_id, timezone="America/New_York")

    assert response.status_code == 200
    result = response.json()["tool_calls"][0]["result"]
    assert result["start"] == "0001-01-01T00:00:00+00:00"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "chosen", "unfinished"),
    [
        ("My average this month", analyze("this_month"), True),
        (
            "My average from 1 to 31 December",
            analyze("dates", start="12-01", end="12-31"),
            True,
        ),
        ("Средний сахар за день", analyze("today"), True),
        # Counted back from now, so there is nothing left of them.
        ("My average in the last 5 hours", analyze("past_hours", n=5), False),
        ("Средний сахар за месяц", analyze("past_months", n=1), False),
    ],
)
async def test_unfinished_period_ends_now_and_the_answer_says_so(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    chosen: ToolRequests,
    unfinished: bool,
):
    use_now(NOW)
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(quoting(question, chosen), explain))

    response = await ask(client, dataset_id, question=question, timezone="Asia/Tokyo")

    [tool_call] = response.json()["tool_calls"]
    result = tool_call["result"]
    assert result["end"] == tool_call["arguments"]["end"] == "2026-12-17T22:20:00+09:00"
    assert result["start"] == tool_call["arguments"]["start"]
    # The day that has begun belongs to the period.
    assert result["last_day"] == "2026-12-17"
    said = re.search(
        "has not finished yet|ещё не закончился", response.json()["answer"]
    )
    assert (said is not None) is unfinished
    meaning = facts_given(provider.calls[1][0])["period"]
    assert ("has not finished yet" in meaning) is unfinished


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("now", "timezone", "period", "kind", "start", "end", "last_day", "dates"),
    [
        (
            "2026-12-26T10:30:00+00:00",
            "Europe/Berlin",
            "last week",
            "last_week",
            "2026-12-14T00:00:00+01:00",
            "2026-12-21T00:00:00+01:00",
            "2026-12-20",
            "14–20 December 2026",
        ),
        # The first moment after that week. In UTC it is still Sunday.
        (
            "2026-12-20T23:00:00+00:00",
            "Europe/Berlin",
            "last week",
            "last_week",
            "2026-12-14T00:00:00+01:00",
            "2026-12-21T00:00:00+01:00",
            "2026-12-20",
            "14–20 December 2026",
        ),
        # The week ends in the next year.
        (
            "2027-01-05T15:00:00+00:00",
            "America/New_York",
            "last week",
            "last_week",
            "2026-12-28T00:00:00-05:00",
            "2027-01-04T00:00:00-05:00",
            "2027-01-03",
            "28 December 2026 – 3 January 2027",
        ),
        # Clocks went forward on the last day.
        (
            "2026-03-31T10:00:00+00:00",
            "Europe/Berlin",
            "last week",
            "last_week",
            "2026-03-23T00:00:00+01:00",
            "2026-03-30T00:00:00+02:00",
            "2026-03-29",
            "23–29 March 2026",
        ),
        (
            "2026-12-26T10:30:00+00:00",
            "Europe/Berlin",
            "last year",
            "last_year",
            "2025-01-01T00:00:00+01:00",
            "2026-01-01T00:00:00+01:00",
            "2025-12-31",
            "1 January – 31 December 2025",
        ),
    ],
    ids=["week", "Monday 00:00", "new year", "clock change", "year"],
)
async def test_answer_has_the_days_that_the_period_includes(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    now: str,
    timezone: str,
    period: str,
    kind: str,
    start: str,
    end: str,
    last_day: str,
    dates: str,
):
    use_now(now)
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(analyze(kind), explain))

    response = await ask(
        client, dataset_id, question=f"My average {period}", timezone=timezone
    )

    assert response.status_code == 200
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["result"] == {
        "start": start,
        "end": end,
        "first_day": start[:10],
        "last_day": last_day,
        "timezone": timezone,
        "measurement_count": 0,
        "insufficient_data": True,
    }
    assert response.json()["answer"].startswith(f"The period: {dates}. There")


# --- Both readings of the period have to agree ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "chosen"),
    [
        ("Средний сахар за 48 часов", analyze("past_days", n=2)),
        ("Средний сахар за неделю", analyze("past_days", n=7)),
        ("Средний сахар за неделю", analyze("past_weeks", n=1)),
        ("My average for the last year", analyze("past_months", n=12)),
        ("My average for the last year", analyze("past_years", n=1)),
        # The model says "a year" and not which one.
        ("Средний сахар за год", analyze("year")),
        ("Средний сахар за месяц", analyze("month")),
        ("My average last month", IN_NOVEMBER),
        ("My average in November", analyze("month", month=11, year=2026)),
        ("My average in November", analyze("dates", start="11-01", end="11-30")),
        ("Средний сахар 5 ноября", analyze("dates", start="11-05", end="11-05")),
        (
            "My average from 28 December to 3 January 2026",
            analyze("dates", start="12-28", end="01-03", year=2026),
        ),
        ("Средний сахар ночью 5 ноября", analyze("night", start="11-05", end="11-05")),
        ("Средний сахар в ночь с 5 на 6 ноября", analyze("night", end="11-06")),
        (
            "Средний сахар в ночь с 5 на 6 ноября",
            analyze("night", start="11-05", end="11-06"),
        ),
        # What does not belong to the kind is ignored.
        ("My average", analyze("all_data", n=0, month=0, start="", end="")),
        ("My average yesterday", analyze("yesterday", n=1)),
    ],
)
async def test_readings_with_the_same_bounds_agree(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    chosen: ToolRequests,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    provider = use_provider(ScriptedProvider(quoting(question, chosen), explain))

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 1
    assert len(provider.calls) == 2


# What the real model chose at times, or could choose.
MISREAD = [
    ("Какой средний сахар с начала месяца?", analyze("this_month"), analyze()),
    ("Средний сахар за месяц", analyze("past_months", n=1), analyze("this_month")),
    (
        "What was my average last week?",
        analyze("last_week"),
        analyze("past_weeks", n=1),
    ),
    ("My average in November", IN_NOVEMBER, analyze("month", month=11, year=2024)),
    # No period at all.
    ("My average in November", IN_NOVEMBER, analyze("month")),
    ("My average in November", IN_NOVEMBER, analyze("month", month="November")),
    ("My average in November", IN_NOVEMBER, analyze("november")),
    ("My average in November", IN_NOVEMBER, analyze("dates", start="5", end="12")),
    ("My average in November", IN_NOVEMBER, analyze("month", month=11, year=2099)),
    ("Средний сахар за 10 дней", analyze("past_days", n=10), analyze("past_days")),
    # From that day on, not that day.
    (
        "Средний сахар 5 ноября",
        analyze("dates", start="11-05", end="11-05"),
        analyze("dates", start="11-05"),
    ),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("question", "right", "wrong"), MISREAD)
async def test_another_period_is_read_once_more_without_being_told_the_right_one(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    right: ToolRequests,
    wrong: ToolRequests,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    provider = use_provider(
        ScriptedProvider(quoting(question, wrong), quoting(question, right), explain)
    )

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 1
    first, second, _ = provider.calls
    correction = error_given(second[0])
    assert "The period does not fit the question" in correction
    # The same whatever was read, and nothing in the first call tells it either.
    kind = right.requests[0].arguments["period"]["kind"]
    assert not re.search(rf"\d|month|{kind}", correction)
    [instructions, asked] = first[0]
    assert asked == UserMessage(question)
    assert isinstance(instructions, SystemMessage)
    assert not re.search(r"\d|\bday|month|week|year|night", instructions.content)


@pytest.mark.anyio
@pytest.mark.parametrize(("question", "right", "wrong"), MISREAD)
async def test_two_different_readings_end_with_a_clarification(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    right: ToolRequests,
    wrong: ToolRequests,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    provider = use_provider(
        ScriptedProvider(*[quoting(question, wrong)] * 2, right, explain)
    )

    response = await ask(client, dataset_id, question=question)

    assert_no_values(response)
    assert re.search("о каком периоде|which period", response.json()["answer"])
    assert len(provider.calls) == 2


# --- The model has to show what asks for the average ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("Какой у меня обычно сахар?", "обычно"),
        ("What does my sugar average out to?", "average out"),
        ("What's my typical glucose?", "typical glucose"),
        ("УСРЕДНЁННЫЙ сахар?", "усредненный"),
        # Another form of the same word.
        ("Дай среднюю за всё время", "средняя"),
        ("How high was I, on average?", "on average"),
    ],
)
async def test_any_words_of_the_question_can_ask_for_the_average(
    client: AsyncClient, use_provider: UseProvider, question: str, words: str
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    use_provider(ScriptedProvider(quoted(words), explain))

    response = await ask(client, dataset_id, question=question)

    assert len(response.json()["tool_calls"]) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "words"),
    [
        # What the real model answered with an average. It has nothing to show.
        ("Как мой сахар?", "мой сахар"),
        ("How is my sugar?", "How is my sugar"),
        ("Какой у меня уровень глюкозы?", "Какой у меня уровень глюкозы"),
        # Not in the question.
        ("Как мой сахар?", "средний"),
        ("How is my sugar?", "average"),
        ("How is my sugar at the meantime?", "mean"),
        ("How is my sugar?", "?"),
    ],
)
async def test_an_average_that_the_question_does_not_ask_for_is_declined(
    client: AsyncClient, use_provider: UseProvider, question: str, words: str
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    provider = use_provider(ScriptedProvider(quoted(words), explain))

    response = await ask(client, dataset_id, question=question)

    assert_no_values(response)
    assert len(provider.calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "kind", "words"),
    [
        ("Как мой сахар за неделю?", {"kind": "past_weeks", "n": 1}, "сахар за неделю"),
        ("Glucose last week", {"kind": "last_week"}, "Glucose last week"),
    ],
)
async def test_the_period_does_not_ask_for_the_average(
    client: AsyncClient,
    use_provider: UseProvider,
    question: str,
    kind: dict[str, Any],
    words: str,
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    use_provider(ScriptedProvider(quoted(words, **kind), explain))

    assert_no_values(await ask(client, dataset_id, question=question))


@pytest.mark.anyio
async def test_an_average_without_a_quote_can_be_requested_again(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    provider = use_provider(ScriptedProvider(quoted(""), analyze(), explain))

    response = await ask(client, dataset_id, question="My average")

    assert len(response.json()["tool_calls"]) == 1
    assert "metric_words do not show" in str(provider.calls[1][0][-1])


@pytest.mark.anyio
@pytest.mark.parametrize("words", ["", "average"])
async def test_an_average_that_still_cannot_be_shown_is_declined(
    client: AsyncClient, use_provider: UseProvider, words: str
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    use_provider(ScriptedProvider(quoted(""), quoted(words), explain))

    assert_no_values(await ask(client, dataset_id, question="How is my sugar?"))


def quoted(words: str, **period: Any) -> ToolRequests:
    [request] = analyze(**period).requests
    return ToolRequests(
        (ToolRequest(request.name, request.arguments | {"metric_words": words}),)
    )


# --- Refusals and clarifications ---


def assert_no_values(response: Response) -> None:
    assert response.status_code == 200
    assert response.json()["tool_calls"] == []
    assert not re.search(r"\d[.,]\d|ммоль|mmol", response.json()["answer"])


REASONS = {
    DeclineReason.OTHER_CALCULATION: ("пока недоступен", "not available yet"),
    DeclineReason.SEVERAL_QUESTIONS: ("несколько вопросов", "several questions"),
    DeclineReason.PART_OF_THE_TIME: ("по времени суток", "by time of day"),
    DeclineReason.UNCLEAR_PERIOD: ("о каком периоде", "which period"),
    DeclineReason.MEDICAL: ("к врачу", "your doctor"),
    DeclineReason.OFF_TOPIC: ("не о ваших измерениях", "not about your glucose"),
}


@pytest.mark.anyio
@pytest.mark.parametrize("russian", [True, False], ids=["Russian", "English"])
@pytest.mark.parametrize("reason", DeclineReason)
async def test_model_declines_with_a_reason_that_the_backend_words(
    client: AsyncClient, use_provider: UseProvider, reason: DeclineReason, russian: bool
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    provider = use_provider(ScriptedProvider(decline(reason)))

    response = await ask(
        client,
        dataset_id,
        question="Как там мой сахар?" if russian else "How is my sugar?",
    )

    assert_no_values(response)
    answer = response.json()["answer"]
    assert REASONS[reason][0 if russian else 1] in answer
    # What can be asked instead.
    examples = ("на прошлой неделе", "last week")
    assert examples[0 if russian else 1] in answer
    assert len(provider.calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    "requests",
    [
        together(analyze(), decline("several_questions")),
        together(decline("several_questions"), analyze()),
        ToolRequests((ToolRequest("decline", {"reason": "other"}),)),
        ToolRequests((ToolRequest("decline", {}),)),
        # "How was my sugar?" names no value, and the model says so.
        ToolRequests(
            (
                ToolRequest(
                    "analyze_period",
                    {"metric": "not_named", "period": {"kind": "all_data"}},
                ),
            )
        ),
        # A metric that there is not yet.
        ToolRequests(
            (
                ToolRequest(
                    "analyze_period",
                    {"metric": "maximum", "period": {"kind": "all_data"}},
                ),
            )
        ),
    ],
    ids=["after", "before", "unknown reason", "no reason", "not named", "other metric"],
)
@pytest.mark.parametrize("corrected", [False, True])
async def test_whatever_else_is_requested_a_refusal_leaves_no_values(
    client: AsyncClient,
    use_provider: UseProvider,
    requests: ToolRequests,
    corrected: bool,
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    before = [analyze("yesterday")] if corrected else []
    provider = use_provider(ScriptedProvider(*before, requests))

    response = await ask(client, dataset_id)

    assert_no_values(response)
    assert len(provider.calls) == len(before) + 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "named"),
    [
        ("Средний сахар за квартал", ["«квартал»", "один точный период"]),
        ("What was my average since November?", ['"since"', "one exact period"]),
        ("Средний сахар в октябре и ноябре", ["только про один период"]),
        ("Is my average higher than in November?", ["only answer about one period"]),
        ("Средний сахар за ноябрь выше 8?", ["Предел", "без предела"]),
        ("Was my average above 8?", ["limit", "without one"]),
        ("Средний сахар по ночам за ноябрь", ["по времени суток", "к врачу"]),
        ("My average on weekends", ["by time of day", "your doctor"]),
        ("My average on 29 February 2025", ["There is no such period"]),
        ("Средний сахар 30 февраля", ["Такого периода нет"]),
        ("My average in January 2099", ["There is no such period"]),
        ("My average in the last 999999999 days", ["There is no such period"]),
    ],
)
async def test_unclear_period_is_asked_about_without_the_model(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    named: list[str],
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    provider = use_provider(ScriptedProvider(IN_NOVEMBER, explain))

    response = await ask(client, dataset_id, question=question)

    assert_no_values(response)
    for text in named:
        assert text in response.json()["answer"]
    assert provider.calls == []


# --- The model has to call exactly one tool ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("unusable", "told"),
    [
        (TextAnswer("The average was 7.3 mmol/L."), "called no tool"),
        (ToolRequests((ToolRequest("drop_dataset", {}),)), "Unknown tool"),
        (ToolRequests((ToolRequest("analyze_period", {}),)), "Invalid arguments"),
        (
            ToolRequests(
                (ToolRequest("analyze_period", {"metric": "average", "period": "all"}),)
            ),
            "Invalid arguments",
        ),
    ],
    ids=["text", "unknown tool", "no arguments", "period is text"],
)
async def test_unusable_choice_is_given_back_once(
    client: AsyncClient,
    use_provider: UseProvider,
    unusable: TextAnswer | ToolRequests,
    told: str,
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    provider = use_provider(ScriptedProvider(unusable, analyze(), explain))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert "6.5 mmol/L" in response.json()["answer"]
    correction = provider.calls[1][0][-1]
    assert isinstance(correction, UserMessage | ToolResultMessage)
    assert told in correction.content

    use_provider(ScriptedProvider(unusable, unusable, analyze(), explain))
    response = await ask(client, dataset_id)

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}


@pytest.mark.anyio
async def test_two_analyses_are_not_one_choice(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, measured(*OCTOBER))
    two = together(analyze(), analyze("yesterday"))
    provider = use_provider(
        ScriptedProvider(two, decline("several_questions"), explain)
    )

    response = await ask(client, dataset_id)

    assert_no_values(response)
    results = provider.calls[1][0][-2:]
    assert all(
        isinstance(result, ToolResultMessage)
        and "exactly one tool" in json.loads(result.content)["error"]
        for result in results
    )

    # The same one twice is one.
    use_provider(ScriptedProvider(together(analyze(), analyze()), explain))
    response = await ask(client, dataset_id)
    assert len(response.json()["tool_calls"]) == 1


# --- What the model is given ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "language"),
    [("What is my average?", "English"), ("Какой у меня средний сахар?", "Russian")],
)
async def test_model_receives_the_question_and_only_the_meaning_of_the_result(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    language: str,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    provider = use_provider(
        ScriptedProvider(
            quoting(question, analyze()), TextAnswer("It is good."), explain
        )
    )

    response = await ask(client, dataset_id, question=f"  {question}\n")

    assert response.status_code == 200
    assert all(
        [tool.name for tool in tools] == ["analyze_period", "decline"]
        for _, tools in provider.calls
    )
    instructions, asked, *exchange = provider.calls[-1][0]
    assert asked == UserMessage(question)
    assert isinstance(instructions, SystemMessage)
    # The real model answered some English questions in Russian or French.
    assert instructions.content.endswith(f"and of the answer: {language}")
    given = [
        message.content
        for message in (instructions, *exchange)
        if isinstance(message, SystemMessage | ToolResultMessage | UserMessage)
    ]
    # The instructions, the facts and the correction, all without any value or date.
    assert len(given) == 3
    assert not re.search(r"\d", " ".join(given))
    assert facts_given(exchange).keys() == {"period", "average", "coverage"}


@pytest.mark.anyio
async def test_parameters_name_every_kind_of_period(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(decline()))

    await ask(client, dataset_id)

    [(_, [analysis, _])] = provider.calls
    parameters: dict[str, Any] = analysis.parameters["properties"]
    assert parameters["metric"]["enum"] == [
        "average",
        "measurement_count",
        "not_named",
    ]
    kinds: Sequence[str] = parameters["period"]["properties"]["kind"]["enum"]
    assert set(kinds) == {
        *("all_data", "today", "yesterday", "night", "month", "year", "dates"),
        *("past_hours", "past_days", "past_weeks", "past_months", "past_years"),
        *("this_week", "last_week", "this_month", "last_month"),
        *("this_year", "last_year"),
    }
