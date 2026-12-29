import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.llm.provider import (
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)
from tests.assistant import (
    ask,
    create_dataset,
    errors_given,
    measured,
    without_bounds,
)
from tests.llm import ScriptedProvider, UseNow, UseProvider

LAST_HOUR = {"period": "last_hours", "n": 1}
# The last hour is then from 10:00 to 11:00.
ELEVEN = "2026-12-15T11:00:00+00:00"
DEFAULT_LIMITS = {"lower_bound": 3.9, "upper_bound": 10.0}


def time_in_range(*arguments: dict[str, Any]) -> ToolRequests:
    return ToolRequests(
        tuple(ToolRequest("get_time_in_range", each) for each in arguments)
    )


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


def given_to_the_model(provider: ScriptedProvider) -> dict[str, Any]:
    """The last tool result that the model received."""
    message = provider.calls[-1][0][-1]
    assert isinstance(message, ToolResultMessage)
    content = json.loads(message.content)
    assert isinstance(content, dict)
    return content


# Only the first 15 minutes of the 35 after 10:05 are covered.
GAP = on(15, ("10:00", "5.0"), ("10:05", "12.0"), ("10:40", "3.0"), ("10:45", "6.0"))


@pytest.mark.anyio
async def test_time_in_range_has_percentages_and_durations(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    dataset_id = await create_dataset(client, GAP)
    provider = use_provider(
        ScriptedProvider(time_in_range(LAST_HOUR), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id, timezone="Europe/Berlin")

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
            "arguments": {**LAST_HOUR, **DEFAULT_LIMITS, **bounds},
            "result": result,
        }
    ]
    given = given_to_the_model(provider)
    note = given.pop("note")
    assert given == without_bounds(result)
    for rule in [
        "do not add below and above",
        "percentages and durations",
        "hours and days",
        "only the time covered by data",
        "covered_duration",
        "only part of the period",
    ]:
        assert rule in note
    assert "not finished" not in note


@pytest.mark.anyio
async def test_measurement_before_the_period_holds_into_it(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    inside = [(time, "5.0") for time in ("10:10", "10:20", "10:30", "10:40")]
    dataset_id = await create_dataset(client, on(15, ("09:50", "12.0"), *inside))
    provider = use_provider(
        ScriptedProvider(time_in_range(LAST_HOUR), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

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
    assert "only part of the period" not in given_to_the_model(provider)["note"]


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
    use_provider(
        ScriptedProvider(time_in_range({"period": "previous_week"}), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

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
    provider = use_provider(
        ScriptedProvider(time_in_range({"period": "today"}), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    result = response.json()["tool_calls"][0]["result"]
    assert result["in_range_duration"] == result["covered_duration"] == "55 min"
    assert result["in_range_percentage"] == 100.0
    assert result["below_range_duration"] == result["above_range_duration"] == "0 min"
    assert result["coverage_percentage"] == 91.7
    assert result["low_coverage"] is False
    assert "not finished" in given_to_the_model(provider)["note"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("day", "start", "hours"),
    [
        ("03-29", datetime(2026, 3, 28, 23, tzinfo=UTC), 23),
        ("10-25", datetime(2026, 10, 24, 22, tzinfo=UTC), 25),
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
    period = {"period": "dates", "start": day, "end": day, "year": 2026}
    use_provider(ScriptedProvider(time_in_range(period), TextAnswer("Done")))

    response = await ask(client, dataset_id, timezone="Europe/Berlin")

    result = response.json()["tool_calls"][0]["result"]
    assert result["in_range_duration"] == result["covered_duration"] == f"{hours} h"
    assert result["coverage_percentage"] == 100.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("limits", "applied", "in_range"),
    [
        # 3.9 and 10.0 themselves are in range.
        ({}, (3.9, 10.0), "30 min"),
        ({"lower_bound": 3.95}, (3.95, 10.0), "20 min"),
        ({"upper_bound": 10.01}, (3.9, 10.01), "40 min"),
        ({"lower_bound": 3.89, "upper_bound": 11}, (3.89, 11.0), "50 min"),
    ],
    ids=["default", "lower", "upper", "both"],
)
async def test_each_limit_has_its_own_default_and_is_compared_exactly(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    limits: dict[str, float],
    applied: tuple[float, float],
    in_range: str,
):
    use_now(ELEVEN)
    values = ["3.89", "3.9", "7.0", "10.0", "10.01"]
    times = [f"10:{minute}" for minute in ("00", "10", "20", "30", "40")]
    dataset_id = await create_dataset(
        client, on(15, *zip(times, values, strict=True), ("10:50", "20.0"))
    )
    use_provider(
        ScriptedProvider(time_in_range(LAST_HOUR | limits), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    [tool_call] = response.json()["tool_calls"]
    for shown in (tool_call["arguments"], tool_call["result"]):
        assert (shown["lower_bound"], shown["upper_bound"]) == applied
    assert tool_call["result"]["in_range_duration"] == in_range


@pytest.mark.anyio
@pytest.mark.parametrize(
    "limits",
    [
        {"lower_bound": 0},
        {"lower_bound": -3.9},
        {"upper_bound": 0},
        {"lower_bound": "3.9"},
        {"lower_bound": True},
        {"lower_bound": None},
        {"upper_bound": float("inf")},
        {"upper_bound": float("nan")},
        {"upper_bound": 10**400},
        {"lower_bound": 8, "upper_bound": 4},
        {"lower_bound": 8, "upper_bound": 8},
        # Not below the default of the other one.
        {"lower_bound": 10},
        {"upper_bound": 3.9},
        {"limit": 8},
    ],
    ids=lambda limits: repr(limits)[:40],
)
async def test_invalid_limits_are_an_argument_error(
    client: AsyncClient, use_provider: UseProvider, limits: dict[str, Any]
):
    dataset_id = await create_dataset(client)
    provider = use_provider(
        ScriptedProvider(time_in_range(LAST_HOUR | limits), TextAnswer("Not possible"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["tool_calls"] == []
    [error] = errors_given(provider.calls[1][0])
    assert "Invalid arguments" in error


@pytest.mark.anyio
async def test_invalid_period_of_time_in_range_is_not_guessed(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(
        ScriptedProvider(
            time_in_range({"period": "last_week"} | DEFAULT_LIMITS),
            TextAnswer("Not supported"),
        )
    )

    response = await ask(client, dataset_id)

    assert response.json()["tool_calls"] == []
    [error] = errors_given(provider.calls[1][0])
    assert "Examples of valid ones" in error


@pytest.mark.anyio
async def test_measurement_before_the_period_does_not_make_the_data_sufficient(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(ELEVEN)
    times = ("09:50", "10:10", "10:20", "10:30")
    dataset_id = await create_dataset(
        client, on(15, *((time, "5.0") for time in times))
    )
    provider = use_provider(
        ScriptedProvider(time_in_range(LAST_HOUR), TextAnswer("Not enough data"))
    )

    response = await ask(client, dataset_id)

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
    assert given_to_the_model(provider) == without_bounds(result)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("period", "bound", "day"),
    [
        ("today", "2026-12-15T00:00:00+00:00", "2026-12-15"),
        ("all_data", None, None),
    ],
)
async def test_period_without_any_duration_is_insufficient_data(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    period: str,
    bound: str | None,
    day: str | None,
):
    use_now("2026-12-15T00:00:00+00:00")
    dataset_id = await create_dataset(client)
    use_provider(
        ScriptedProvider(time_in_range({"period": period}), TextAnswer("No data"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["tool_calls"] == [
        {
            "name": "get_time_in_range",
            "arguments": {
                "period": period,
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
    provider = use_provider(ScriptedProvider(TextAnswer("Done")))

    await ask(client, dataset_id)

    [(messages, tools)] = provider.calls
    [tool] = [tool for tool in tools if tool.name == "get_time_in_range"]
    assert "only some of the time in a period" in tool.description
    assert "report_unsupported_filter" in tool.description
    assert tool.parameters["required"] == ["period"]
    for limit in ("lower_bound", "upper_bound"):
        description = tool.parameters["properties"][limit]["description"]
        assert "only if the question names it" in description
    [statistics] = [tool for tool in tools if tool.name == "get_statistics"]
    assert "lower_bound" not in statistics.parameters["properties"]
    instructions = messages[0]
    assert isinstance(instructions, SystemMessage)
    for rule in ["always with covered_duration", "give below and above separately"]:
        assert rule in instructions.content


def whole_day(number: int, **limits: float) -> dict[str, Any]:
    date = f"12-{number:02}"
    return {"period": "dates", "start": date, "end": date, "year": 2026} | limits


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
    provider = use_provider(
        ScriptedProvider(
            time_in_range(whole_day(1)), time_in_range(whole_day(2)), TextAnswer("Done")
        )
    )

    response = await ask(client, dataset_id)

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
    given = given_to_the_model(provider)
    [comparison] = given["compared_with"]
    assert comparison["in_range_percentage"] == {
        "difference": 11.1,
        "higher_in": second_days,
    }
    assert "percentage points" in given["note"]


@pytest.mark.anyio
async def test_difference_is_calculated_from_exact_percentages(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, [*FIRST, *THIRD])
    use_provider(
        ScriptedProvider(time_in_range(whole_day(1), whole_day(3)), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    first, third = (call["result"] for call in response.json()["tool_calls"])
    assert first["above_range_percentage"] == 88.9
    assert third["above_range_percentage"] == 44.4
    [comparison] = third["compared_with"]
    # 88.89 - 44.44, although the rounded ones differ by 44.5.
    assert comparison["above_range_percentage"]["difference"] == 44.4


@pytest.mark.anyio
async def test_only_time_in_range_with_the_same_limits_is_compared(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, [*FIRST, *SECOND])
    statistics = ToolRequests((ToolRequest("get_statistics", whole_day(1)),))
    use_provider(
        ScriptedProvider(
            statistics,
            time_in_range(
                whole_day(1, upper_bound=11),
                whole_day(1),
                # The defaults, but named.
                whole_day(2, lower_bound=3.9, upper_bound=10),
            ),
            TextAnswer("Done"),
        )
    )

    response = await ask(client, dataset_id)

    calls = response.json()["tool_calls"]
    compared = [len(call["result"].get("compared_with", [])) for call in calls]
    assert compared == [0, 0, 0, 1]


@pytest.mark.anyio
@pytest.mark.parametrize("days", [(1, 2), (2, 1)])
async def test_time_in_range_with_too_little_data_is_not_compared(
    client: AsyncClient, use_provider: UseProvider, days: tuple[int, int]
):
    dataset_id = await create_dataset(client, [*FIRST, *SECOND[:3]])
    provider = use_provider(
        ScriptedProvider(time_in_range(*map(whole_day, days)), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert "compared_with" not in response.text
    assert "compared_with" not in str(provider.calls[-1][0][2:])


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ("Such a filter is not supported.", []),
        ("Not supported. The range is 3.9 to 10.0 mmol/L.", []),
        # The comparison with the second day is left out together with it.
        ("In range 55.6%. Nights are not supported.", [(3, False)]),
        ("In range for 10 min. Nights are not supported.", [(2, False)]),
        ("It rose by 33.3 pp. Nights are not supported.", [(2, False), (3, True)]),
    ],
    ids=["nothing", "limits", "percentage", "duration", "difference"],
)
async def test_refusal_keeps_only_the_time_in_range_it_uses(
    client: AsyncClient,
    use_provider: UseProvider,
    answer: str,
    kept: list[tuple[int, bool]],
):
    dataset_id = await create_dataset(client, [*SECOND, *THIRD])
    use_provider(
        ScriptedProvider(time_in_range(whole_day(2), whole_day(3)), TextAnswer(answer))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    results = [call["result"] for call in response.json()["tool_calls"]]
    assert [
        (int(result["first_day"][-2:]), "compared_with" in result) for result in results
    ] == kept


@pytest.mark.anyio
@pytest.mark.parametrize(
    "answer",
    [
        "In range for 10 min of 45 min, 22.2%. Coverage is 3.1%.",
        "В диапазоне 10 минут, выше 35 минут. Есть данные за 45 минут.",
        "The limits are 3.9 and 10.0 mmol/L. Below: 0%, 0 min.",
        "It rose from 22.2% to 55.6%, by 33.3 pp or 33,3 п. п.",
        # From the question.
        "You asked about 2 hours 30 minutes.",
        # From the arguments of the period.
        "In the last 36 hours there was too little data.",
    ],
)
async def test_answer_can_repeat_everything_of_time_in_range(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow, answer: str
):
    use_now("2026-12-26T10:30:00+00:00")
    dataset_id = await create_dataset(client, [*SECOND, *THIRD])
    requests = time_in_range(
        whole_day(2), whole_day(3), {"period": "last_hours", "n": 36}
    )
    provider = use_provider(ScriptedProvider(requests, TextAnswer(answer)))

    response = await ask(
        client, dataset_id, question="Was I in range for 2 h 30 min on 2 December?"
    )

    assert response.status_code == 200
    assert response.json()["answer"] == answer
    assert len(provider.calls) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("answer", "own"),
    [
        # Below and above together.
        ("Outside the range for 50.5% of the time.", "50.5"),
        ("Outside the range for 24 h 20 min.", "24 h 20 min"),
        # The difference between the durations.
        ("Above for 20 min longer than in range.", "20 min"),
        # Converted, shortened or rounded.
        ("Above for 1 day 10 min.", "1 day 10 min"),
        ("Above for 1450 minutes.", "1450 minutes"),
        ("Above for 24 hours.", "24 hours"),
        ("Above for about 25 hours.", "25 hours"),
        # Equal to a limit, which is not a length.
        ("Above for 10 hours.", "10 hours"),
    ],
)
async def test_calculated_share_or_duration_is_corrected_once_and_never_returned(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    answer: str,
    own: str,
):
    use_now("2026-12-26T10:30:00+00:00")
    # In range for 23 h 50 min (49.5%), below for 10 min (0.3%)
    # and above for 24 h 10 min (50.2%).
    monday, tuesday = (datetime(2026, 12, day, tzinfo=UTC) for day in (14, 15))
    dataset_id = await create_dataset(
        client,
        [
            *every_5_minutes(monday, monday + timedelta(minutes=10), "3.0"),
            *every_5_minutes(monday + timedelta(minutes=10), tuesday, "5.0"),
            *every_5_minutes(tuesday, tuesday + timedelta(days=1), "12.0"),
        ],
    )
    week = time_in_range({"period": "previous_week"})
    provider = use_provider(
        ScriptedProvider(week, TextAnswer(answer), TextAnswer(answer))
    )

    response = await ask(client, dataset_id, question="How long was I out of range?")

    assert response.status_code == 502
    correction = provider.calls[2][0][-1]
    assert isinstance(correction, UserMessage)
    assert f"these numbers: {own}." in correction.content
    assert "covered_duration" in correction.content
