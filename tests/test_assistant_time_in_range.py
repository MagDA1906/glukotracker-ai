from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.llm.provider import SystemMessage, ToolRequests
from tests.assistant import (
    DATA_RANGE,
    ask,
    create_dataset,
    explain,
    facts_given,
    measured,
    statistics,
    time_in_range,
    together,
)
from tests.llm import ScriptedProvider, UseNow, UseProvider

IN_THE_LAST_HOUR = "Was I in range in the last hour?"
# The last hour is then from 10:00 to 11:00.
ELEVEN = "2026-12-15T11:00:00+00:00"
DEFAULT_LIMITS = {"lower_bound": 3.9, "upper_bound": 10.0}


# What a question such as "Was I in range?" asks for.
TIME_IN_RANGE = time_in_range(["in_range"], ["percentage"])
CHOICE = {"parts": ["in_range"], "units": ["percentage"]}
OUT_OF_RANGE = time_in_range(["below_range", "above_range"], ["duration"])


def on(day: int, *measurements: tuple[str, str]) -> list[dict[str, str]]:
    """Measurements of a day in December 2026, each with its time of day in UTC."""
    return [
        {"measured_at": f"2026-12-{day:02}T{time}Z", "value": value}
        for time, value in measurements
    ]


def every_5_minutes(start: datetime, end: datetime, value: str) -> list[dict[str, str]]:
    count = (end - start) // timedelta(minutes=5)
    return measured(
        *((start + number * timedelta(minutes=5), value) for number in range(count))
    )


# Only the first 15 minutes of the 35 after 10:05 are covered.
GAP = on(15, ("10:00", "5.0"), ("10:05", "12.0"), ("10:40", "3.0"), ("10:45", "6.0"))


@pytest.mark.anyio
async def test_time_in_range_has_percentages_and_durations(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    dataset_id = await create_dataset(client, GAP)
    provider = use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(
        client, dataset_id, question=IN_THE_LAST_HOUR, timezone="Europe/Berlin"
    )

    assert response.status_code == 200
    bounds = {
        "start": "2026-12-15T11:00:00+01:00",
        "end": "2026-12-15T12:00:00+01:00",
    }
    result = {
        **bounds,
        "first_day": "2026-12-15",
        "last_day": "2026-12-15",
        "timezone": "Europe/Berlin",
        "lower_bound": 3.9,
        "upper_bound": 10.0,
        "in_range_percentage": 50.0,
        "below_range_percentage": 12.5,
        "above_range_percentage": 37.5,
        "in_range_duration": "20 min",
        "below_range_duration": "5 min",
        "above_range_duration": "15 min",
        "coverage_percentage": 66.7,
        "covered_duration": "40 min",
        "measurement_count": 4,
        "low_coverage": True,
    }
    assert response.json()["tool_calls"] == [
        {
            "name": "get_time_in_range",
            "arguments": {
                "period": "last_hours",
                "n": 1,
                **CHOICE,
                **DEFAULT_LIMITS,
                **bounds,
            },
            "result": result,
        }
    ]
    facts = facts_given(provider.calls[1][0])
    assert facts.keys() == {"p1", "limits", "p1_in_range_percentage", "p1_coverage"}
    assert (
        "as a percentage of the time that has data" in facts["p1_in_range_percentage"]
    )
    answer = response.json()["answer"]
    assert "the last hour from 11:00 to 12:00 on 15 December 2026" in answer
    assert "The target range: 3.9–10.0 mmol/L." in answer
    assert "the time in range was 50.0%." in answer
    # Low Coverage is always stated.
    assert "the data covers only 66.7%." in answer


@pytest.mark.anyio
async def test_measurement_before_the_period_holds_into_it(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    inside = [(time, "5.0") for time in ("10:10", "10:20", "10:30", "10:40")]
    dataset_id = await create_dataset(client, on(15, ("09:50", "12.0"), *inside))
    provider = use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=IN_THE_LAST_HOUR)

    result = response.json()["tool_calls"][0]["result"]
    assert result["in_range_duration"] == "45 min"
    assert result["in_range_percentage"] == 90.0
    assert result["below_range_duration"] == "0 min"
    assert result["below_range_percentage"] == 0.0
    assert result["above_range_duration"] == "5 min"
    assert result["above_range_percentage"] == 10.0
    assert result["covered_duration"] == "50 min"
    assert result["coverage_percentage"] == 83.3
    assert result["low_coverage"] is False
    # It is not one of the measurements in the period.
    assert result["measurement_count"] == 4
    assert "p1_coverage" not in facts_given(provider.calls[1][0])


@pytest.mark.anyio
async def test_partly_covered_week_is_not_scaled_up(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now("2026-12-26T10:30:00+00:00")
    monday, tuesday, wednesday = (
        datetime(2026, 12, day, tzinfo=UTC) for day in (14, 15, 16)
    )
    dataset_id = await create_dataset(
        client,
        [
            *every_5_minutes(monday, tuesday, "5.0"),
            *every_5_minutes(tuesday, wednesday, "12.0"),
        ],
    )
    use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question="Was I in range last week?")

    result = response.json()["tool_calls"][0]["result"]
    assert (result["first_day"], result["last_day"]) == ("2026-12-14", "2026-12-20")
    assert result["in_range_duration"] == "24 h"
    assert result["in_range_percentage"] == 49.8
    assert result["below_range_duration"] == "0 min"
    assert result["below_range_percentage"] == 0.0
    assert result["above_range_duration"] == "24 h 10 min"
    assert result["above_range_percentage"] == 50.2
    assert result["covered_duration"] == "48 h 10 min"
    assert result["coverage_percentage"] == 28.7
    assert result["low_coverage"] is True
    assert result["measurement_count"] == 576


@pytest.mark.anyio
async def test_last_value_of_an_unfinished_period_holds_only_until_now(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now("2026-12-15T01:00:00+00:00")
    times = ("00:00", "00:15", "00:30", "00:50")
    dataset_id = await create_dataset(
        client, on(15, *((time, "5.0") for time in times))
    )
    use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question="Was I in range today?")

    result = response.json()["tool_calls"][0]["result"]
    assert result["in_range_duration"] == result["covered_duration"] == "55 min"
    assert result["in_range_percentage"] == 100.0
    assert result["below_range_duration"] == result["above_range_duration"] == "0 min"
    assert result["coverage_percentage"] == 91.7
    assert result["low_coverage"] is False
    assert "not finished" in response.json()["answer"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("day", "start", "hours"),
    [
        ("29 March", datetime(2026, 3, 28, 23, tzinfo=UTC), 23),
        ("25 October", datetime(2026, 10, 24, 22, tzinfo=UTC), 25),
    ],
)
async def test_day_on_which_clocks_change_has_its_real_length(
    client: AsyncClient,
    use_provider: UseProvider,
    day: str,
    start: datetime,
    hours: int,
):
    dataset_id = await create_dataset(
        client, every_5_minutes(start, start + timedelta(hours=hours), "5.0")
    )
    use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(
        client,
        dataset_id,
        question=f"Was I in range on {day} 2026?",
        timezone="Europe/Berlin",
    )

    result = response.json()["tool_calls"][0]["result"]
    assert result["in_range_duration"] == result["covered_duration"] == f"{hours} h"
    assert result["coverage_percentage"] == 100.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "part", "applied", "in_range"),
    [
        # 3.9 and 10.0 themselves are in range.
        ("How long was I in range", "in_range", (3.9, 10.0), "30 min"),
        ("How long was I below 3.95", "below_range", (3.95, 10.0), "20 min"),
        ("How long was I above 10.01", "above_range", (3.9, 10.01), "40 min"),
        ("How long was I between 3.89 and 11", "in_range", (3.89, 11.0), "50 min"),
    ],
    ids=["default", "lower", "upper", "both"],
)
async def test_each_limit_has_its_own_default_and_is_compared_exactly(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    part: str,
    applied: tuple[float, float],
    in_range: str,
):
    use_now(ELEVEN)
    values = ["3.89", "3.9", "7.0", "10.0", "10.01"]
    times = [f"10:{minute}" for minute in ("00", "10", "20", "30", "40")]
    dataset_id = await create_dataset(
        client, on(15, *zip(times, values, strict=True), ("10:50", "20.0"))
    )
    use_provider(ScriptedProvider(time_in_range([part], ["duration"]), explain))

    response = await ask(client, dataset_id, question=f"{question} in the last hour?")

    [tool_call] = response.json()["tool_calls"]
    for shown in (tool_call["arguments"], tool_call["result"]):
        assert (shown["lower_bound"], shown["upper_bound"]) == applied
    assert tool_call["result"]["in_range_duration"] == in_range


@pytest.mark.anyio
async def test_measurement_before_the_period_does_not_make_the_data_sufficient(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    times = ("09:50", "10:10", "10:20", "10:30")
    dataset_id = await create_dataset(
        client, on(15, *((time, "5.0") for time in times))
    )
    provider = use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=IN_THE_LAST_HOUR)

    # Equal dicts: durations and all other fields are absent, not null.
    result = {
        "start": "2026-12-15T10:00:00+00:00",
        "end": ELEVEN,
        "first_day": "2026-12-15",
        "last_day": "2026-12-15",
        "timezone": "UTC",
        "measurement_count": 3,
        "insufficient_data": True,
    }
    assert response.json()["tool_calls"][0]["result"] == result
    assert facts_given(provider.calls[1][0]).keys() == {"p1", "p1_too_few"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "period", "bound", "day"),
    [
        (
            "Was I in range today?",
            "today",
            "2026-12-15T00:00:00+00:00",
            "2026-12-15",
        ),
        ("Was I in range?", "all_data", None, None),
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
    use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    assert response.json()["tool_calls"] == [
        {
            "name": "get_time_in_range",
            "arguments": {
                "period": period,
                **CHOICE,
                **DEFAULT_LIMITS,
                "start": bound,
                "end": bound,
            },
            "result": {
                "start": bound,
                "end": bound,
                "first_day": day,
                "last_day": day,
                "timezone": "UTC",
                "measurement_count": 0,
                "insufficient_data": True,
            },
        }
    ]


@pytest.mark.anyio
async def test_model_is_told_how_to_use_time_in_range(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(DATA_RANGE, explain))

    await ask(client, dataset_id)

    messages, tools = provider.calls[0]
    [tool] = [tool for tool in tools if tool.name == "get_time_in_range"]
    assert "only some of the time in a period" in tool.description
    assert "report_unsupported_filter" in tool.description
    instructions = messages[0]
    assert isinstance(instructions, SystemMessage)
    assert "one of the time that has data" in instructions.content


def on_days(*days: int) -> str:
    named = " and ".join(f"on {day} December 2026" for day in days)
    return f"Was I in range {named}?"


# In range for 5 of 45 minutes (11.11%), below for none and above for 40 (88.89%).
FIRST = on(1, ("10:00", "5.0"), ("10:05", "12.0"), ("10:15", "12.0"), ("10:30", "12.0"))
# In range for 10 of 45 minutes (22.22%), below for none and above for 35 (77.78%).
SECOND = on(
    2, ("10:00", "5.0"), ("10:10", "12.0"), ("10:20", "12.0"), ("10:30", "12.0")
)
# In range for 25 of 45 minutes (55.56%), below for none and above for 20 (44.44%).
THIRD = on(3, ("10:00", "5.0"), ("10:10", "5.0"), ("10:25", "12.0"), ("10:30", "12.0"))


@pytest.mark.anyio
async def test_backend_calculates_the_difference_between_percentages(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, [*FIRST, *SECOND])
    provider = use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=on_days(1, 2))

    first, second = (call["result"] for call in response.json()["tool_calls"])
    assert "compared_with" not in first
    first_days = {"first_day": "2026-12-01", "last_day": "2026-12-01"}
    second_days = {"first_day": "2026-12-02", "last_day": "2026-12-02"}
    first_bounds = {
        "start": "2026-12-01T00:00:00+00:00",
        "end": "2026-12-02T00:00:00+00:00",
    }
    second_bounds = {
        "start": "2026-12-02T00:00:00+00:00",
        "end": "2026-12-03T00:00:00+00:00",
    }
    assert (first["in_range_percentage"], second["in_range_percentage"]) == (11.1, 22.2)
    assert second["compared_with"] == [
        {
            **first_bounds,
            **first_days,
            "in_range_percentage": {
                "difference": 11.1,
                "higher_in": second_bounds | second_days,
            },
            "below_range_percentage": {"difference": 0.0, "higher_in": None},
            "above_range_percentage": {
                "difference": 11.1,
                "higher_in": first_bounds | first_days,
            },
        }
    ]
    facts = facts_given(provider.calls[1][0])
    assert "lower than" in facts["p1_in_range_than_p2"]
    assert (
        "was 11.1 percentage points lower than for 2 December"
        in (response.json()["answer"])
    )


@pytest.mark.anyio
async def test_difference_is_calculated_from_exact_percentages(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, [*FIRST, *THIRD])
    use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=on_days(1, 3))

    first, third = (call["result"] for call in response.json()["tool_calls"])
    assert first["above_range_percentage"] == 88.9
    assert third["above_range_percentage"] == 44.4
    [comparison] = third["compared_with"]
    # 88.89 - 44.44, although the rounded ones differ by 44.5.
    assert comparison["above_range_percentage"]["difference"] == 44.4


@pytest.mark.anyio
async def test_time_in_range_is_not_compared_with_statistics(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, [*FIRST, *SECOND])
    use_provider(ScriptedProvider(together(statistics("mean"), TIME_IN_RANGE), explain))

    response = await ask(
        client,
        dataset_id,
        question="My average and time in range on 1 December and on 2 December",
    )

    calls = response.json()["tool_calls"]
    compared = [len(call["result"].get("compared_with", [])) for call in calls]
    assert compared == [0, 1, 0, 1]


@pytest.mark.anyio
@pytest.mark.parametrize("days", [(1, 2), (2, 1)])
async def test_time_in_range_with_too_little_data_is_not_compared(
    client: AsyncClient, use_provider: UseProvider, days: tuple[int, int]
):
    dataset_id = await create_dataset(client, [*FIRST, *SECOND[:3]])
    provider = use_provider(ScriptedProvider(TIME_IN_RANGE, explain))

    response = await ask(client, dataset_id, question=on_days(*days))

    assert response.status_code == 200
    assert "compared_with" not in response.text
    assert not [name for name in facts_given(provider.calls[-1][0]) if "than" in name]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "choice", "stated"),
    [
        (
            "How long was I out of range last week?",
            OUT_OF_RANGE,
            [
                "below the range was 10 min out of 48 h 10 min with data",
                "above the range was 24 h 10 min out of 48 h 10 min with data",
            ],
        ),
        (
            "Сколько часов я был в диапазоне на прошлой неделе?",
            time_in_range(["in_range"], ["duration"]),
            ["23 ч 50 мин из 48 ч 10 мин с данными", "охватывают только 28,7%"],
        ),
    ],
)
async def test_duration_is_stated_with_the_covered_duration(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    choice: ToolRequests,
    stated: list[str],
):
    use_now("2026-12-26T10:30:00+00:00")
    monday, tuesday = (datetime(2026, 12, day, tzinfo=UTC) for day in (14, 15))
    dataset_id = await create_dataset(
        client,
        [
            *every_5_minutes(monday, monday + timedelta(minutes=10), "3.0"),
            *every_5_minutes(monday + timedelta(minutes=10), tuesday, "5.0"),
            *every_5_minutes(tuesday, tuesday + timedelta(days=1), "12.0"),
        ],
    )
    use_provider(ScriptedProvider(choice, explain))

    response = await ask(client, dataset_id, question=question)

    assert response.status_code == 200
    for text in stated:
        assert text in response.json()["answer"]
