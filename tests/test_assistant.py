import asyncio
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any, Self
from uuid import UUID, uuid4

import pytest
from httpx import (
    AsyncClient,
    ByteStream,
    ConnectError,
    MockTransport,
    Request,
    Response,
)
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection

from app.llm.ollama import OllamaProvider
from app.llm.provider import (
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
    Message,
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)
from app.services.assistant.tools import (
    UNFINISHED_NOTE,
    VALUES_NOTE,
)
from tests.llm import ScriptedProvider, UseDeadline, UseProvider
from tests.users import api_client, insert_user

DATASETS = "/api/v1/datasets"
DATA_RANGE = ToolRequests((ToolRequest("get_dataset_data_range", {}),))
MEASUREMENTS = [
    {"measured_at": "2026-11-03T08:00:00Z", "value": "7.31"},
    {"measured_at": "2026-11-01T06:30:00Z", "value": "4.17"},
    {"measured_at": "2026-12-05T21:15:00Z", "value": "11.83"},
]


async def create_dataset(
    client: AsyncClient,
    measurements: list[dict[str, str]] | None = None,
    name: str = "Mine",
) -> str:
    created = await client.post(DATASETS, json={"name": name})
    dataset_id = created.json()["id"]
    if measurements:
        stored = await client.post(
            f"{DATASETS}/{dataset_id}/measurements/bulk",
            json={"measurements": measurements},
        )
        assert stored.status_code == 201
    return dataset_id


async def ask(client: AsyncClient, dataset_id: str, **body: Any) -> Response:
    # Escaped by json.dumps, so that an unpaired surrogate can be sent.
    return await client.post(
        f"{DATASETS}/{dataset_id}/ask",
        content=json.dumps({"question": "What period does my data cover?"} | body),
        headers={"Content-Type": "application/json"},
    )


def ollama(handler: Callable[[Request], Any]) -> OllamaProvider:
    return OllamaProvider(
        base_url="http://ollama.test",
        model="qwen3.5:4b",
        thinking=True,
        transport=MockTransport(handler),
    )


@pytest.mark.anyio
async def test_answer_comes_with_the_tool_that_ran(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("From 1 November.")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json() == {
        "answer": "From 1 November.",
        "tool_calls": [
            {
                "name": "get_dataset_data_range",
                "arguments": {},
                "result": {
                    "first_measurement_at": "2026-11-01T06:30:00+00:00",
                    "last_measurement_at": "2026-12-05T21:15:00+00:00",
                    "measurement_count": 3,
                },
            }
        ],
    }


@pytest.mark.anyio
async def test_empty_dataset_has_a_data_range_without_times(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("There is no data.")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["tool_calls"][0]["result"] == {
        "first_measurement_at": None,
        "last_measurement_at": None,
        "measurement_count": 0,
    }


@pytest.mark.anyio
async def test_time_that_does_not_exist_in_the_time_zone_is_given_in_utc(
    client: AsyncClient, use_provider: UseProvider
):
    # In New York this moment would be before the first year of the calendar.
    dataset_id = await create_dataset(
        client, [{"measured_at": "0001-01-01T00:00:00Z", "value": "5.40"}]
    )
    use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("Done")))

    response = await ask(client, dataset_id, timezone="America/New_York")

    assert response.status_code == 200
    result = response.json()["tool_calls"][0]["result"]
    assert result["first_measurement_at"] == "0001-01-01T00:00:00+00:00"


@pytest.mark.anyio
async def test_tool_calls_show_what_ran_and_not_what_the_model_claims(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    claim = "I ran get_dataset_data_range and get_statistics."
    use_provider(ScriptedProvider(TextAnswer(claim)))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json() == {"answer": claim, "tool_calls": []}


@pytest.mark.anyio
async def test_model_receives_the_context_and_tool_results(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("Done")))
    before = datetime.now(UTC)

    response = await ask(
        client, dataset_id, question="  Что в данных?\n", timezone="Asia/Tokyo"
    )

    assert response.status_code == 200
    (first_messages, tools), (second_messages, _) = provider.calls
    system, question = first_messages
    assert isinstance(system, SystemMessage)
    assert question == UserMessage("Что в данных?")
    assert [tool.name for tool in tools] == [
        "report_unsupported_filter",
        "get_dataset_data_range",
        "get_statistics",
    ]

    # Times are given in the User's time zone: the model must not convert them.
    assert "Asia/Tokyo" in system.content
    assert "2026-11-01T15:30:00+09:00" in system.content
    assert "2026-12-06T06:15:00+09:00" in system.content
    current = re.search(r"Current time: (\S+)", system.content)
    assert current is not None
    now = datetime.fromisoformat(current[1])
    assert now.utcoffset() == timedelta(hours=9)
    assert before - timedelta(seconds=1) <= now <= datetime.now(UTC)

    # The model sees the same result as the client.
    request, result = second_messages[2:]
    assert request == DATA_RANGE
    assert isinstance(result, ToolResultMessage)
    assert result.tool_name == "get_dataset_data_range"
    assert json.loads(result.content) == response.json()["tool_calls"][0]["result"]
    assert json.loads(result.content) == {
        "first_measurement_at": "2026-11-01T15:30:00+09:00",
        "last_measurement_at": "2026-12-06T06:15:00+09:00",
        "measurement_count": 3,
    }


def statistics(*periods: dict[str, Any]) -> ToolRequests:
    return ToolRequests(
        tuple(ToolRequest("get_statistics", period) for period in periods)
    )


ALL_DATA = {"period": "all_data"}


def values(tool_call: dict[str, Any]) -> dict[str, Any]:
    """The result of statistics without its period."""
    period = {"start", "end", "first_day", "last_day", "timezone"}
    assert tool_call["result"].keys() >= period
    return {k: v for k, v in tool_call["result"].items() if k not in period}


def without_bounds(result: dict[str, Any]) -> dict[str, Any]:
    """What the model sees of the result that the client gets."""
    return {k: v for k, v in result.items() if k not in {"start", "end"}}


def measured(*measurements: tuple[datetime, str]) -> list[dict[str, str]]:
    return [
        {"measured_at": measured_at.isoformat(), "value": value}
        for measured_at, value in measurements
    ]


@pytest.mark.anyio
async def test_statistics_of_all_data(client: AsyncClient, use_provider: UseProvider):
    dataset_id = await create_dataset(
        client,
        [*MEASUREMENTS, {"measured_at": "2026-11-20T12:00:00Z", "value": "6.25"}],
    )
    provider = use_provider(ScriptedProvider(statistics(ALL_DATA), TextAnswer("7.4")))

    response = await ask(client, dataset_id, timezone="Asia/Tokyo")

    assert response.status_code == 200
    bounds = {
        "start": "2026-11-01T15:30:00+09:00",
        "end": "2026-12-06T06:30:00+09:00",
    }
    result = {
        **bounds,
        "first_day": "2026-11-01",
        "last_day": "2026-12-06",
        "timezone": "Asia/Tokyo",
        # 29.56 / 4 = 7.39
        "mean": 7.4,
        "minimum": 4.2,
        "maximum": 11.8,
        "measurement_count": 4,
    }
    assert response.json()["tool_calls"] == [
        {
            "name": "get_statistics",
            "arguments": {"period": "all_data", **bounds},
            "result": result,
        }
    ]
    given = provider.calls[1][0][-1]
    assert isinstance(given, ToolResultMessage)
    assert given.tool_name == "get_statistics"
    assert json.loads(given.content) == {
        "first_day": "2026-11-01",
        "last_day": "2026-12-06",
        "timezone": "Asia/Tokyo",
        "mean": 7.4,
        "minimum": 4.2,
        "maximum": 11.8,
        "measurement_count": 4,
        # Only for the model: a rule next to the values, which it follows better.
        "note": VALUES_NOTE,
    }


@pytest.mark.anyio
async def test_half_is_rounded_up(client: AsyncClient, use_provider: UseProvider):
    moments = [datetime(2026, 11, 1, hour, tzinfo=UTC) for hour in range(4)]
    values = ["4.25", "6.45", "6.45", "8.65"]
    dataset_id = await create_dataset(
        client, measured(*zip(moments, values, strict=True))
    )
    use_provider(ScriptedProvider(statistics(ALL_DATA), TextAnswer("Done")))

    response = await ask(client, dataset_id)

    result = response.json()["tool_calls"][0]["result"]
    assert (result["mean"], result["minimum"], result["maximum"]) == (6.5, 4.3, 8.7)


@pytest.mark.anyio
async def test_two_periods_are_compared_at_the_same_now(
    client: AsyncClient, use_provider: UseProvider
):
    now = datetime.now(UTC)
    recent = [
        (now - timedelta(hours=hours), value)
        for hours, value in [(1, "5.00"), (2, "6.00"), (3, "7.00"), (4, "8.00")]
    ]
    # Older than 24 hours, whatever the calendar day.
    older = (now - timedelta(hours=25), "15.00")
    dataset_id = await create_dataset(client, measured(older, *recent))
    day, week = {"period": "last_hours", "n": 24}, {"period": "last_days", "n": 7}
    use_provider(
        ScriptedProvider(statistics(day, week), statistics(day), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    first, second, repeated = response.json()["tool_calls"]
    assert values(first) == {
        "mean": 6.5,
        "minimum": 5.0,
        "maximum": 8.0,
        "measurement_count": 4,
    }
    assert second["result"].pop("compared_with")
    assert values(second) == {
        "mean": 8.2,
        "minimum": 5.0,
        "maximum": 15.0,
        "measurement_count": 5,
    }
    assert first["arguments"].items() >= day.items()
    assert second["arguments"].items() >= week.items()
    end = datetime.fromisoformat(first["arguments"]["end"])
    assert now <= end <= datetime.now(UTC)
    for call, length in [(first, timedelta(days=1)), (second, timedelta(days=7))]:
        assert datetime.fromisoformat(call["arguments"]["end"]) == end
        start = datetime.fromisoformat(call["arguments"]["start"])
        assert end - start == length
    # Another model call later, now is still the same. The period is compared with
    # the other one and not with itself.
    assert repeated["arguments"] == first["arguments"]
    [comparison] = repeated["result"].pop("compared_with")
    assert repeated["result"] == first["result"]
    assert comparison["start"] == second["result"]["start"]


# Four measurements in each. The means are 6.54 and 8.25.
OCTOBER = [
    (datetime(2025, 10, 10, hour, tzinfo=UTC), value)
    for hour, value in enumerate(["5.04", "6.04", "7.04", "8.04"])
]
NOVEMBER = [
    (datetime(2025, 11, 10, hour, tzinfo=UTC), value)
    for hour, value in enumerate(["5.00", "8.00", "9.00", "11.00"])
]


def month(number: int) -> dict[str, Any]:
    return {"period": "month", "month": number, "year": 2025}


@pytest.mark.anyio
@pytest.mark.parametrize("in_one_call", [True, False])
async def test_backend_calculates_the_difference_between_periods(
    client: AsyncClient, use_provider: UseProvider, in_one_call: bool
):
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    requests = (
        [statistics(month(10), month(11))]
        if in_one_call
        else [statistics(month(10)), statistics(month(11))]
    )
    provider = use_provider(ScriptedProvider(*requests, TextAnswer("Done")))

    response = await ask(client, dataset_id, timezone="Europe/Berlin")

    assert response.status_code == 200
    october, november = response.json()["tool_calls"]
    assert "compared_with" not in october["result"]
    days = {"first_day": "2025-10-01", "last_day": "2025-10-31"}
    in_november = {"first_day": "2025-11-01", "last_day": "2025-11-30"}
    november_bounds = {
        "start": "2025-11-01T00:00:00+01:00",
        "end": "2025-12-01T00:00:00+01:00",
    }

    def differences(higher_in: dict[str, str]) -> dict[str, Any]:
        return {
            # 1.71, although the rounded means are 6.5 and 8.3.
            "mean": {"difference": 1.7, "higher_in": higher_in},
            # 5.04 and 5.00
            "minimum": {"difference": 0.0, "higher_in": None},
            "maximum": {"difference": 3.0, "higher_in": higher_in},
        }

    assert (october["result"]["mean"], november["result"]["mean"]) == (6.5, 8.3)
    assert november["result"]["compared_with"] == [
        {
            "start": october["result"]["start"],
            "end": october["result"]["end"],
            **days,
            **differences(november_bounds | in_november),
        }
    ]
    given = provider.calls[-1][0][-1]
    assert isinstance(given, ToolResultMessage)
    assert json.loads(given.content)["compared_with"] == [
        {**days, **differences(in_november)}
    ]


@pytest.mark.anyio
async def test_each_period_is_compared_once_with_every_earlier_one(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER))
    year = {"period": "year", "year": 2025}
    use_provider(
        ScriptedProvider(
            # November is requested twice.
            statistics(month(11), month(11), month(10), year),
            TextAnswer("Done"),
        )
    )

    response = await ask(client, dataset_id)

    def means(tool_call: dict[str, Any]) -> list[tuple[str, float, str]]:
        return [
            (
                comparison["first_day"],
                comparison["mean"]["difference"],
                comparison["mean"]["higher_in"]["first_day"],
            )
            for comparison in tool_call["result"]["compared_with"]
        ]

    first, repeated, october, whole_year = response.json()["tool_calls"]
    assert repeated == first
    assert "compared_with" not in first["result"]
    assert means(october) == [("2025-11-01", 1.7, "2025-11-01")]
    # 7.395 for the year
    assert means(whole_year) == [
        ("2025-11-01", 0.9, "2025-11-01"),
        ("2025-10-01", 0.9, "2025-01-01"),
    ]


@pytest.mark.anyio
async def test_higher_period_is_named_even_if_the_rounded_values_are_equal(
    client: AsyncClient, use_provider: UseProvider
):
    moments = [
        datetime(2025, number, 10, hour, tzinfo=UTC)
        for number in (10, 11)
        for hour in range(4)
    ]
    dataset_id = await create_dataset(
        client, measured(*zip(moments, ["8.34"] * 4 + ["8.25"] * 4, strict=True))
    )
    use_provider(ScriptedProvider(statistics(month(10), month(11)), TextAnswer("Done")))

    response = await ask(client, dataset_id)

    october, november = (call["result"] for call in response.json()["tool_calls"])
    assert october["mean"] == november["mean"] == 8.3
    [comparison] = november["compared_with"]
    assert comparison["mean"] == {
        "difference": 0.1,
        "higher_in": {
            "start": "2025-10-01T00:00:00+00:00",
            "end": "2025-11-01T00:00:00+00:00",
            "first_day": "2025-10-01",
            "last_day": "2025-10-31",
        },
    }


@pytest.mark.anyio
@pytest.mark.parametrize("months", [(10, 11), (11, 10)])
async def test_withheld_values_are_not_revealed_by_a_difference(
    client: AsyncClient, use_provider: UseProvider, months: tuple[int, int]
):
    dataset_id = await create_dataset(client, measured(*OCTOBER, *NOVEMBER[:3]))
    provider = use_provider(
        ScriptedProvider(statistics(*map(month, months)), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert "compared_with" not in response.text
    assert "compared_with" not in str(provider.calls[-1][0][2:])


@pytest.mark.anyio
@pytest.mark.parametrize("count", [0, 1, 3])
async def test_too_few_measurements_give_no_values(
    client: AsyncClient, use_provider: UseProvider, count: int
):
    now = datetime.now(UTC)
    inside = [(now - timedelta(hours=hours), "5.55") for hours in range(1, count + 1)]
    # Neither of these lifts the count to 4.
    outside = [(now - timedelta(hours=25), "5.55"), (now + timedelta(hours=1), "5.55")]
    dataset_id = await create_dataset(client, measured(*inside, *outside))
    provider = use_provider(
        ScriptedProvider(
            statistics({"period": "last_days", "n": 1}), TextAnswer("Not enough data")
        )
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    [tool_call] = response.json()["tool_calls"]
    # Equal dicts: the other fields are absent, not null.
    assert values(tool_call) == {"measurement_count": count, "insufficient_data": True}
    given = provider.calls[1][0][-1]
    assert isinstance(given, ToolResultMessage)
    assert json.loads(given.content) == without_bounds(tool_call["result"])


@pytest.mark.anyio
async def test_all_data_of_an_empty_dataset_is_insufficient(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(statistics(ALL_DATA), TextAnswer("No data")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["tool_calls"] == [
        {
            "name": "get_statistics",
            "arguments": {"period": "all_data", "start": None, "end": None},
            "result": {
                "start": None,
                "end": None,
                "first_day": None,
                "last_day": None,
                "timezone": "UTC",
                "measurement_count": 0,
                "insufficient_data": True,
            },
        }
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments",
    [
        {"period": None},
        {"period": {"kind": "all_data"}},
        {"n": 7},
        {"period": "last_week"},
        {"period": "last_days"},
        {"period": "last_days", "n": 0},
        {"period": "last_hours", "n": -1},
        {"period": "last_weeks"},
        {"period": "last_months", "n": 0},
        {"period": "year"},
        {"period": "year", "year": "2025"},
        {"period": "this_year", "year": 2026},
        {"period": "last_days", "n": 1.5},
        {"period": "last_days", "n": "7"},
        {"period": "last_days", "n": True},
        {"period": "last_days", "n": 10**30},
        {"period": "all_data", "n": 7},
        {"period": "all_data", "dataset_id": "x"},
        {"period": "yesterday", "n": 1},
        {"period": "month"},
        {"period": "month", "month": 0},
        {"period": "month", "month": 13},
        {"period": "month", "month": "11"},
        {"period": "month", "month": 11, "year": 0},
        {"period": "month", "month": 11, "year": 10000},
        {"period": "dates", "start": "11-05"},
        {"period": "dates", "start": "2026-11-05", "end": "2026-11-12"},
        {"period": "dates", "start": "11-5", "end": "11-12"},
    ],
    ids=repr,
)
async def test_invalid_period_is_not_guessed(
    client: AsyncClient, use_provider: UseProvider, arguments: dict[str, Any]
):
    dataset_id = await create_dataset(client)
    invalid = ToolRequests((ToolRequest("get_statistics", arguments),))
    provider = use_provider(ScriptedProvider(invalid, TextAnswer("Not supported")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["tool_calls"] == []
    messages, _ = provider.calls[1]
    [error] = errors_given(messages)
    assert "Invalid arguments" in error


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("period", "start", "end"),
    [
        (
            {"period": "month", "month": 10, "year": 2025},
            # Clocks go back on 26 October.
            "2025-10-01T00:00:00+02:00",
            "2025-11-01T00:00:00+01:00",
        ),
        (
            {"period": "dates", "start": "10-01", "end": "10-31", "year": 2025},
            "2025-10-01T00:00:00+02:00",
            "2025-11-01T00:00:00+01:00",
        ),
    ],
    ids=["month", "dates"],
)
async def test_calendar_period_follows_the_time_zone_of_the_request(
    client: AsyncClient,
    use_provider: UseProvider,
    period: dict[str, Any],
    start: str,
    end: str,
):
    dataset_id = await create_dataset(
        client,
        [
            {"measured_at": "2025-09-30T21:59:59Z", "value": "15.00"},
            {"measured_at": "2025-09-30T22:00:00Z", "value": "5.00"},
            {"measured_at": "2025-10-10T12:00:00Z", "value": "6.00"},
            {"measured_at": "2025-10-20T12:00:00Z", "value": "7.00"},
            {"measured_at": "2025-10-31T22:59:59Z", "value": "8.00"},
            {"measured_at": "2025-10-31T23:00:00Z", "value": "15.00"},
        ],
    )
    use_provider(ScriptedProvider(statistics(period), TextAnswer("6.5")))

    response = await ask(client, dataset_id, timezone="Europe/Berlin")

    assert response.status_code == 200
    assert response.json()["tool_calls"] == [
        {
            "name": "get_statistics",
            # The bounds replace the days that were requested.
            "arguments": period | {"start": start, "end": end},
            "result": {
                "start": start,
                "end": end,
                "first_day": "2025-10-01",
                "last_day": "2025-10-31",
                "timezone": "Europe/Berlin",
                "mean": 6.5,
                "minimum": 5.0,
                "maximum": 8.0,
                "measurement_count": 4,
            },
        }
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("period", "note"),
    [
        ({"period": "this_month"}, {"note": UNFINISHED_NOTE}),
        # The end day has not finished anywhere, whatever the time of the test.
        (
            {"period": "dates", "start": "01-01", "end": "12-31"},
            {"note": UNFINISHED_NOTE},
        ),
        ({"period": "this_year"}, {"note": UNFINISHED_NOTE}),
        # Counted back from now, so there is nothing left of them.
        ({"period": "last_hours", "n": 5}, {}),
        ({"period": "last_months", "n": 2}, {}),
    ],
    ids=repr,
)
async def test_unfinished_period_ends_now_and_its_last_day_is_today(
    client: AsyncClient,
    use_provider: UseProvider,
    period: dict[str, Any],
    note: dict[str, str],
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(statistics(period), TextAnswer("Done")))
    before = datetime.now(UTC)

    response = await ask(client, dataset_id, timezone="Asia/Tokyo")

    after = datetime.now(UTC)
    [tool_call] = response.json()["tool_calls"]
    result = tool_call["result"]
    assert result["timezone"] == "Asia/Tokyo"
    end = datetime.fromisoformat(result["end"])
    assert before <= end <= after
    assert end.utcoffset() == timedelta(hours=9)
    # The day that has begun belongs to the period.
    assert result["last_day"] == end.date().isoformat()
    # The client sees the same bounds in both places.
    for bound in ("start", "end"):
        assert result[bound] == tool_call["arguments"][bound]
    # The model does not see end, and often did not compare last_day with today.
    messages, _ = provider.calls[1]
    instructions, given = messages[0], messages[-1]
    assert isinstance(given, ToolResultMessage)
    assert json.loads(given.content) == without_bounds(result) | note
    assert "note" not in result
    assert isinstance(instructions, SystemMessage)
    assert "says that the period has not finished yet, say so" in instructions.content
    # The days alone would present the last 5 hours as a whole day.
    assert "they are not whole days" in instructions.content


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("now", "timezone", "period", "start", "end", "last_day"),
    [
        (
            "2026-12-26T10:30:00+00:00",
            "Europe/Berlin",
            {"period": "previous_week"},
            "2026-12-14T00:00:00+01:00",
            "2026-12-21T00:00:00+01:00",
            "2026-12-20",
        ),
        # The first moment after that week. In UTC it is still Sunday.
        (
            "2026-12-20T23:00:00+00:00",
            "Europe/Berlin",
            {"period": "previous_week"},
            "2026-12-14T00:00:00+01:00",
            "2026-12-21T00:00:00+01:00",
            "2026-12-20",
        ),
        # The week ends in the next year.
        (
            "2027-01-05T15:00:00+00:00",
            "America/New_York",
            {"period": "previous_week"},
            "2026-12-28T00:00:00-05:00",
            "2027-01-04T00:00:00-05:00",
            "2027-01-03",
        ),
        # Clocks went forward on the last day.
        (
            "2026-03-31T10:00:00+00:00",
            "Europe/Berlin",
            {"period": "previous_week"},
            "2026-03-23T00:00:00+01:00",
            "2026-03-30T00:00:00+02:00",
            "2026-03-29",
        ),
        (
            "2026-12-26T10:30:00+00:00",
            "Europe/Berlin",
            {"period": "month", "month": 11},
            "2026-11-01T00:00:00+01:00",
            "2026-12-01T00:00:00+01:00",
            "2026-11-30",
        ),
        (
            "2026-12-26T10:30:00+00:00",
            "Europe/Berlin",
            {"period": "previous_year"},
            "2025-01-01T00:00:00+01:00",
            "2026-01-01T00:00:00+01:00",
            "2025-12-31",
        ),
        # Midnight: today has begun, although nothing of it is over.
        (
            "2026-12-20T23:00:00+00:00",
            "Europe/Berlin",
            {"period": "today"},
            "2026-12-21T00:00:00+01:00",
            "2026-12-21T00:00:00+01:00",
            "2026-12-21",
        ),
    ],
    ids=[
        "week",
        "Monday 00:00",
        "new year",
        "clock change",
        "month",
        "year",
        "midnight",
    ],
)
async def test_model_is_given_the_days_that_the_period_includes(
    client: AsyncClient,
    use_provider: UseProvider,
    monkeypatch: pytest.MonkeyPatch,
    now: str,
    timezone: str,
    period: dict[str, Any],
    start: str,
    end: str,
    last_day: str,
):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromisoformat(now).astimezone(tz)

    monkeypatch.setattr("app.services.assistant.service.datetime", FixedDatetime)
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(statistics(period), TextAnswer("Done")))

    response = await ask(client, dataset_id, timezone=timezone)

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
    messages, _ = provider.calls[1]
    instructions, given = messages[0], messages[-1]
    assert isinstance(given, ToolResultMessage)
    # Without end: the model named its day, which is not included, as the last one.
    assert json.loads(given.content) == {
        "first_day": start[:10],
        "last_day": last_day,
        "timezone": timezone,
        "measurement_count": 0,
        "insufficient_data": True,
        # Not for the last week on Monday 00:00, although it ends now too.
        **({"note": UNFINISHED_NOTE} if period == {"period": "today"} else {}),
    }
    assert isinstance(instructions, SystemMessage)
    assert "from first_day to last_day, both included" in instructions.content


FOUR_MEASUREMENTS = [*MEASUREMENTS, {"measured_at": "2026-11-20T12:00Z", "value": "6"}]
UNSUPPORTED_FILTER = ToolRequest("report_unsupported_filter", {})


def assert_declined(response: Response, language: str) -> None:
    assert response.status_code == 200
    body = response.json()
    assert body["tool_calls"] == []
    assert {"ru": "не поддерживается", "en": "not supported"}[language] in body[
        "answer"
    ]
    assert not re.search(r"\d", body["answer"])
    # The question can also ask for advice, such as a dose before dinner.
    assert {"ru": "к врачу", "en": "doctor"}[language] in body["answer"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "language"),
    [
        ("What was my average at night last month?", "en"),
        ("Какая средняя глюкоза была по выходным в прошлом месяце?", "ru"),
        ("Сколько инсулина мне уколоть перед обедом?", "ru"),
    ],
)
async def test_named_filter_is_declined_without_the_model(
    client: AsyncClient, use_provider: UseProvider, question: str, language: str
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    # The real model did this, although it had understood the question.
    provider = use_provider(ScriptedProvider(statistics(ALL_DATA), TextAnswer("7.4")))

    response = await ask(client, dataset_id, question=question)

    assert_declined(response, language)
    assert provider.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "before",
    [[], [statistics(ALL_DATA)], [DATA_RANGE] * 3],
    ids=["at once", "after statistics ran", "in the last model call"],
)
@pytest.mark.parametrize(
    "requests",
    [
        (UNSUPPORTED_FILTER,),
        (ToolRequest("get_statistics", ALL_DATA), UNSUPPORTED_FILTER),
        (ToolRequest("report_unsupported_filter", {"filter": "other"}),),
    ],
    ids=["alone", "next to statistics", "invalid argument"],
)
async def test_filter_reported_by_the_model_leaves_no_values(
    client: AsyncClient,
    use_provider: UseProvider,
    before: list[ToolRequests],
    requests: tuple[ToolRequest, ...],
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    provider = use_provider(ScriptedProvider(*before, ToolRequests(requests)))

    response = await ask(
        client, dataset_id, question="What is my average while it is dark outside?"
    )

    assert_declined(response, "en")
    assert len(provider.calls) == len(before) + 1


@pytest.mark.anyio
async def test_refusal_in_the_words_of_the_model_leaves_no_values(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    # The real model did this, although it had a tool to report the filter.
    refusal = "Such a filter is not supported."
    use_provider(ScriptedProvider(statistics(ALL_DATA), TextAnswer(refusal)))

    response = await ask(
        client, dataset_id, question="What is my average while it is dark outside?"
    )

    assert response.status_code == 200
    assert response.json() == {"answer": refusal, "tool_calls": []}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("numbers", "months", "compared"),
    [
        ("The mean is 5.0 mmol/L.", [9], False),
        # The comparison with September is left out together with September.
        ("The mean is 9.0 mmol/L.", [10], False),
        ("The mean rose by 4.0 mmol/L.", [9, 10], True),
    ],
)
async def test_partial_refusal_keeps_only_the_results_it_uses(
    client: AsyncClient,
    use_provider: UseProvider,
    numbers: str,
    months: list[int],
    compared: bool,
):
    dataset_id = await create_dataset(
        client,
        [
            {"measured_at": f"2025-{month}-0{day}T12:00:00Z", "value": value}
            for month, value in [("09", "5.00"), ("10", "9.00")]
            for day in range(1, 5)
        ],
    )
    answer = f"{numbers} The other filter is not supported."
    use_provider(ScriptedProvider(statistics(month(9), month(10)), TextAnswer(answer)))

    response = await ask(client, dataset_id)

    tool_calls = response.json()["tool_calls"]
    assert [call["arguments"]["month"] for call in tool_calls] == months
    assert ("compared_with" in tool_calls[-1]["result"]) is compared


@pytest.mark.anyio
async def test_model_is_told_twice_to_report_a_filter(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(TextAnswer("Done")))

    await ask(client, dataset_id)

    # With the instructions alone the real model still gave values at times.
    [(messages, tools)] = provider.calls
    assert isinstance(messages[0], SystemMessage)
    # "Activity" is there because it gave values for the whole month to a question
    # about the time at work.
    rule = "only some of the time in such a period"
    assert rule in messages[0].content
    assert "an activity" in messages[0].content
    assert "report_unsupported_filter" in messages[0].content
    [statistics_tool] = [tool for tool in tools if tool.name == "get_statistics"]
    assert "only some of the time in a period" in statistics_tool.description
    assert "report_unsupported_filter" in statistics_tool.description


OWN_NUMBER = "The mean is 7.3, its half is 3.7, and the spread is 7.6 mmol/L."


@pytest.mark.anyio
async def test_answer_with_a_number_of_the_model_is_written_again(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    corrected = "The mean is 7.3 mmol/L."
    provider = use_provider(
        ScriptedProvider(
            statistics(ALL_DATA), TextAnswer(OWN_NUMBER), TextAnswer(corrected)
        )
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json()["answer"] == corrected
    assert response.json()["tool_calls"][0]["result"]["mean"] == 7.3
    messages, _ = provider.calls[2]
    assert messages[-2] == TextAnswer(OWN_NUMBER)
    correction = messages[-1]
    assert isinstance(correction, UserMessage)
    # Only the wrong numbers are named.
    assert "these numbers: 3.7, 7.6." in correction.content
    assert "in the language of the question" in correction.content


@pytest.mark.anyio
@pytest.mark.parametrize(
    "script",
    [
        [TextAnswer(OWN_NUMBER)] * 2,
        # Tools can run again after the correction, but there is only one.
        [TextAnswer(OWN_NUMBER), DATA_RANGE, TextAnswer(OWN_NUMBER)],
        # The fourth call is the last one, so nothing can be corrected.
        [DATA_RANGE] * 3 + [TextAnswer(OWN_NUMBER)],
    ],
    ids=["twice", "with a tool in between", "in the last model call"],
)
async def test_answer_with_numbers_of_the_model_is_never_returned(
    client: AsyncClient,
    use_provider: UseProvider,
    logged: Callable[[], str],
    script: list[TextAnswer | ToolRequests],
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    provider = use_provider(ScriptedProvider(*script, TextAnswer("Late")))

    response = await ask(client, dataset_id)

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == len(script)
    text = logged()
    # No statistics ran, so the mean is not known either.
    assert "Answer rejected: numbers=3" in text
    assert "Question failed: stage=numbers error=OwnNumbersError" in text
    # They are health data, even if they are wrong.
    assert "7.6" not in text


@pytest.mark.anyio
async def test_answer_may_repeat_numbers_the_model_was_given(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, FOUR_MEASUREMENTS)
    # The limit is from the question and the count from the instructions.
    answer = "There are 4 measurements. I cannot tell how many were above 9.5 mmol/L."
    provider = use_provider(ScriptedProvider(TextAnswer(answer)))

    response = await ask(client, dataset_id, question="How often was I above 9.5?")

    assert response.json() == {"answer": answer, "tool_calls": []}
    assert len(provider.calls) == 1


@pytest.mark.anyio
async def test_year_that_was_not_named_is_not_in_the_arguments(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    use_provider(
        ScriptedProvider(
            statistics({"period": "month", "month": 1}), TextAnswer("No data")
        )
    )

    response = await ask(client, dataset_id)

    arguments = response.json()["tool_calls"][0]["arguments"]
    assert arguments.keys() == {"period", "month", "start", "end"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("period", "explanation"),
    [
        (
            {"period": "dates", "start": "02-29", "end": "02-29", "year": 2025},
            "2025-02-29 does not exist",
        ),
        ({"period": "month", "month": 1, "year": 9000}, "in the future"),
    ],
    ids=["date that does not exist", "future"],
)
async def test_impossible_period_is_explained_and_not_moved(
    client: AsyncClient,
    use_provider: UseProvider,
    period: dict[str, Any],
    explanation: str,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    answer = "There is no such period."
    provider = use_provider(ScriptedProvider(statistics(period), TextAnswer(answer)))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert response.json() == {"answer": answer, "tool_calls": []}
    [error] = errors_given(provider.calls[1][0])
    assert explanation in error
    assert "do not use another period" in error


@pytest.mark.anyio
async def test_model_receives_no_identifiers_names_or_glucose_values(
    connection: AsyncConnection, use_provider: UseProvider
):
    user_id = await insert_user(connection)
    provider = use_provider(
        ScriptedProvider(DATA_RANGE, statistics(ALL_DATA), TextAnswer("Done"))
    )
    async with api_client(user_id) as client:
        dataset_id = await create_dataset(client, MEASUREMENTS, name="Ada's sensor")
        assert (await ask(client, dataset_id)).status_code == 200

    given = repr(provider.calls)
    # The email of a test User contains the User id.
    for secret in [dataset_id, str(user_id), "example.com", "Ada's sensor"]:
        assert secret not in given
    # An identifier could also be given in another form.
    assert UUID(dataset_id).hex not in given
    assert user_id.hex not in given
    for measurement in MEASUREMENTS:
        assert measurement["value"] not in given


@pytest.mark.anyio
@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": " \n "},
        {"question": "x" * 1001},
        {"question": None},
        {"question": "Data? \ud800"},
        {"timezone": "Mars/Olympus"},
        {"timezone": "America"},
        {"timezone": ""},
        {"timezone": "+03:00"},
        {"timezone": None},
    ],
    ids=repr,
)
async def test_invalid_request_is_rejected_before_the_model(
    client: AsyncClient, use_provider: UseProvider, body: dict[str, Any]
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider())

    response = await ask(client, dataset_id, **body)

    assert response.status_code == 422
    # A question can contain health data, so errors do not repeat it.
    assert all("input" not in error for error in response.json()["detail"])
    assert provider.calls == []


@pytest.mark.anyio
async def test_question_is_required(client: AsyncClient, use_provider: UseProvider):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider())

    response = await client.post(f"{DATASETS}/{dataset_id}/ask", json={})

    assert response.status_code == 422


@pytest.mark.anyio
async def test_question_length_is_checked_after_trimming(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(TextAnswer("Yes")))

    response = await ask(client, dataset_id, question=f"  {'x' * 1000}  ")

    assert response.status_code == 200
    assert provider.calls[0][0][1] == UserMessage("x" * 1000)


@pytest.mark.anyio
async def test_foreign_and_unknown_datasets_never_reach_the_model(
    client: AsyncClient, other_client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider())

    foreign = await ask(other_client, dataset_id)
    unknown = await ask(other_client, str(uuid4()))
    # Declined by the backend itself, but not before the ownership is checked.
    declined = await ask(other_client, dataset_id, question="My average at night?")

    assert declined.status_code == 404
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json() == {"detail": "Dataset not found"}
    assert provider.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "status_code", "detail"),
    [
        (LLMUnavailableError("refused"), 503, "Language model is unavailable"),
        (LLMTimeoutError("too slow"), 504, "Language model did not answer in time"),
        (LLMResponseError("empty"), 502, "Language model gave no usable answer"),
    ],
)
async def test_provider_error_has_its_own_status(
    client: AsyncClient,
    use_provider: UseProvider,
    error: Exception,
    status_code: int,
    detail: str,
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(DATA_RANGE, error))

    response = await ask(client, dataset_id)

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}


@pytest.mark.anyio
async def test_fourth_model_call_can_still_answer(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(*[DATA_RANGE] * 3, TextAnswer("Done")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 3


@pytest.mark.anyio
async def test_there_is_no_fifth_model_call(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(*[DATA_RANGE] * 4, TextAnswer("Late")))

    response = await ask(client, dataset_id)

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == 4


def errors_given(messages: list[Message]) -> list[str]:
    """The errors at the end of the exchange, one per rejected request."""
    requests = [type(message) for message in messages].index(ToolRequests)
    results = messages[requests + 1 :]
    assert all(isinstance(result, ToolResultMessage) for result in results)
    contents = [
        json.loads(result.content)
        for result in results
        if isinstance(result, ToolResultMessage)
    ]
    assert all(content.keys() == {"error"} for content in contents)
    return [content["error"] for content in contents]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("invalid", "explanation"),
    [
        (ToolRequest("drop_dataset", {}), "get_dataset_data_range"),
        (ToolRequest("get_dataset_data_range", {"dataset_id": "x"}), "arguments"),
        (ToolRequest("get_statistics", {}), "all_data"),
    ],
    ids=["unknown tool", "unexpected argument", "missing argument"],
)
async def test_model_can_correct_invalid_requests(
    client: AsyncClient,
    use_provider: UseProvider,
    invalid: ToolRequest,
    explanation: str,
):
    dataset_id = await create_dataset(client)
    valid = DATA_RANGE.requests[0]
    requests = ToolRequests((valid, invalid))
    provider = use_provider(ScriptedProvider(requests, DATA_RANGE, TextAnswer("Done")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    # The valid request next to it did not run either.
    assert len(response.json()["tool_calls"]) == 1
    messages, _ = provider.calls[1]
    assert messages[2] == requests
    not_run, error = errors_given(messages)
    assert "not run" in not_run
    assert explanation in error


def data_ranges(size: int) -> ToolRequests:
    return ToolRequests(DATA_RANGE.requests * size)


@pytest.mark.anyio
async def test_eight_tools_can_run(client: AsyncClient, use_provider: UseProvider):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(data_ranges(5), data_ranges(3), TextAnswer("Done")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 8


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("ran", "rejected", "remaining"),
    [(0, 9, 8), (5, 4, 3), (8, 1, 0)],
)
async def test_requests_over_the_allowance_do_not_run(
    client: AsyncClient,
    use_provider: UseProvider,
    ran: int,
    rejected: int,
    remaining: int,
):
    dataset_id = await create_dataset(client)
    before = [data_ranges(ran)] if ran else []
    provider = use_provider(
        ScriptedProvider(*before, data_ranges(rejected), TextAnswer("Done"))
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == ran
    messages, _ = provider.calls[-1]
    errors = errors_given(messages[-rejected - 1 :])
    assert len(errors) == rejected
    assert all(f"{remaining} more" in error for error in errors)


@pytest.mark.anyio
async def test_rejected_requests_use_no_tool_allowance(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(data_ranges(9), data_ranges(8), TextAnswer("Done")))

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 8


@pytest.mark.anyio
@pytest.mark.parametrize(
    "script",
    [
        [data_ranges(8), DATA_RANGE, DATA_RANGE, DATA_RANGE],
        [ToolRequests((ToolRequest("drop_dataset", {}),))] * 4,
    ],
    ids=["tools used up", "every request rejected"],
)
async def test_model_that_never_answers_gives_502(
    client: AsyncClient, use_provider: UseProvider, script: list[ToolRequests]
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(*script, TextAnswer("Late")))

    response = await ask(client, dataset_id)

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == 4


TIMED_OUT = {"detail": "Language model did not answer in time"}


@pytest.mark.anyio
async def test_deadline_covers_all_model_calls_together(
    client: AsyncClient, use_provider: UseProvider, use_deadline: UseDeadline
):
    dataset_id = await create_dataset(client)

    async def think() -> None:
        await asyncio.sleep(0.4)

    provider = use_provider(
        ScriptedProvider(*[DATA_RANGE] * 3, TextAnswer("Late"), on_call=think)
    )
    use_deadline(1)

    response = await ask(client, dataset_id)

    assert response.status_code == 504
    assert response.json() == TIMED_OUT
    # Each call was fast enough on its own, and the first one was not the last.
    assert len(provider.calls) > 1


@pytest.mark.anyio
async def test_deadline_covers_tools(
    connection: AsyncConnection,
    client: AsyncClient,
    use_provider: UseProvider,
    use_deadline: UseDeadline,
):
    dataset_id = await create_dataset(client)
    slow = False

    def delay(_: Any, cursor: Any, *args: Any) -> None:
        if slow:
            cursor.execute("SELECT pg_sleep(30)")

    async def slow_down() -> None:
        nonlocal slow
        slow = True

    assert connection.sync_connection is not None
    event.listen(connection.sync_connection, "before_cursor_execute", delay)
    provider = use_provider(
        ScriptedProvider(DATA_RANGE, TextAnswer("Late"), on_call=slow_down)
    )
    use_deadline(0.5)

    response = await ask(client, dataset_id)

    assert response.status_code == 504
    assert response.json() == TIMED_OUT
    assert len(provider.calls) == 1


@pytest.mark.anyio
async def test_deadline_covers_a_waiting_ollama(
    client: AsyncClient, use_provider: UseProvider, use_deadline: UseDeadline
):
    dataset_id = await create_dataset(client)

    async def queue(request: Request) -> Response:
        await asyncio.sleep(30)
        return Response(200)

    use_provider(ollama(queue))
    use_deadline(0.2)

    response = await ask(client, dataset_id)

    assert response.status_code == 504
    assert response.json() == TIMED_OUT


@pytest.mark.anyio
async def test_no_transaction_is_open_while_the_model_works(
    connection: AsyncConnection, client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    open_transactions: list[bool] = []

    async def look() -> None:
        # Every transaction of a request is a savepoint on the test connection.
        open_transactions.append(connection.in_nested_transaction())

    use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("Done"), on_call=look))

    assert (await ask(client, dataset_id)).status_code == 200
    assert open_transactions == [False, False]


def ollama_body(message: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "message": message,
        "done": True,
        "prompt_eval_count": 512,
        "eval_count": 34,
    } | changes


def ollama_call(name: str, **arguments: Any) -> dict[str, Any]:
    call = {"function": {"name": name, "arguments": arguments}}
    return ollama_body({"tool_calls": [call], "thinking": "PRIVATE-THOUGHT"})


@pytest.mark.anyio
async def test_model_gets_its_thinking_back_between_the_calls_of_a_question(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    bodies = [
        ollama_call("get_dataset_data_range"),
        ollama_body({"content": "From 1 November."}),
    ]
    sent: list[Request] = []

    def handler(request: Request) -> Response:
        sent.append(request)
        return Response(200, json=bodies.pop(0))

    use_provider(ollama(handler))

    assert (await ask(client, dataset_id)).status_code == 200
    messages = json.loads(sent[1].content)["messages"]
    assert [message["role"] for message in messages[2:]] == ["assistant", "tool"]
    assert messages[2]["thinking"] == "PRIVATE-THOUGHT"


@pytest.fixture
def logged(
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> Callable[[], str]:
    """Everything logged or printed so far, in the most detailed mode."""
    caplog.set_level(logging.DEBUG)

    def read() -> str:
        output = capfd.readouterr()
        return caplog.text + output.out + output.err

    return read


def assert_nothing_private(text: str) -> None:
    # The request to the API is logged by httpx, so logging was captured.
    assert "/ask" in text
    assert "PRIVATE" not in text
    # The Data Range is a tool result and a part of the instructions.
    assert "2026-11-01" not in text
    assert "2026-12-05" not in text


@pytest.mark.anyio
async def test_logs_of_an_answer_show_the_work_and_nothing_private(
    client: AsyncClient, use_provider: UseProvider, logged: Callable[[], str]
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    bodies = [
        ollama_call("PRIVATE-TOOL"),
        ollama_call("get_dataset_data_range", note="PRIVATE-ARGUMENT"),
        ollama_call("get_dataset_data_range"),
        ollama_body({"content": "PRIVATE-ANSWER"}),
    ]
    use_provider(ollama(lambda request: Response(200, json=bodies.pop(0))))

    response = await ask(client, dataset_id, question="PRIVATE-QUESTION")

    assert response.status_code == 200
    assert "PRIVATE-THOUGHT" not in response.text
    text = logged()
    assert_nothing_private(text)
    model_call = r"Model call finished: duration=\d+\.\d+s "
    tokens = "prompt_tokens=512 output_tokens=34"
    assert len(re.findall(model_call + tokens, text)) == 4
    assert text.count("Tool requests rejected") == 2
    tool = r"Tool finished: name=get_dataset_data_range duration=\d+\.\d+s"
    assert len(re.findall(tool, text)) == 1
    assert re.search(r"Question answered: duration=\d+\.\d+s", text)


@pytest.mark.anyio
async def test_logs_of_a_declined_filter_do_not_quote_the_question(
    client: AsyncClient, use_provider: UseProvider, logged: Callable[[], str]
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(ToolRequests((UNSUPPORTED_FILTER,))))

    for question in ["PRIVATE-QUESTION at night", "PRIVATE-QUESTION"]:
        assert (await ask(client, dataset_id, question=question)).status_code == 200

    text = logged()
    assert_nothing_private(text)
    assert text.count("Unsupported filter declined") == 2


def refuse(request: Request) -> Response:
    raise ConnectError("PRIVATE-DETAIL")


def send_corrupt_body(request: Request) -> Response:
    return Response(
        200,
        headers={"Content-Encoding": "gzip"},
        stream=ByteStream(b"PRIVATE-BODY"),
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("failure", "status_code", "stage", "reason"),
    [
        (refuse, 503, "connection", "ConnectError"),
        (
            lambda _: Response(404, json={"error": "PRIVATE-BODY"}),
            503,
            "connection",
            "HTTP 404",
        ),
        (
            lambda _: Response(
                500, json={"error": "XML syntax error on line 1: <PRIVATE>"}
            ),
            502,
            "response parsing",
            "malformed tool request",
        ),
        (send_corrupt_body, 502, "response parsing", "DecodingError"),
        (
            lambda _: Response(200, text="PRIVATE-BODY"),
            502,
            "response parsing",
            "ValidationError",
        ),
        (
            lambda _: Response(
                200, json=ollama_body({"content": "PRIVATE"}, done_reason="length")
            ),
            502,
            "response parsing",
            "truncated",
        ),
        (
            lambda _: Response(200, json=ollama_body({"thinking": "PRIVATE"})),
            502,
            "response parsing",
            "empty",
        ),
    ],
    ids=[
        "refused",
        "error status",
        "malformed tool request",
        "corrupt",
        "not JSON",
        "truncated",
        "empty",
    ],
)
async def test_logs_of_a_failure_show_the_stage_and_nothing_private(
    client: AsyncClient,
    use_provider: UseProvider,
    logged: Callable[[], str],
    failure: Callable[[Request], Response],
    status_code: int,
    stage: str,
    reason: str,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    requests: list[Request] = []

    def handler(request: Request) -> Response:
        requests.append(request)
        if len(requests) == 1:
            return Response(200, json=ollama_call("get_dataset_data_range"))
        return failure(request)

    use_provider(ollama(handler))

    response = await ask(client, dataset_id, question="PRIVATE-QUESTION")

    assert response.status_code == status_code
    # The failed call was not repeated.
    assert len(requests) == 2
    text = logged()
    assert_nothing_private(text)
    assert re.search(
        rf"Question failed: stage={stage} error=LLM\w+Error reason={reason} "
        r"duration=\d+\.\d+s",
        text,
    )


@pytest.mark.anyio
async def test_logs_name_the_stage_when_time_or_model_calls_run_out(
    client: AsyncClient,
    use_provider: UseProvider,
    use_deadline: UseDeadline,
    logged: Callable[[], str],
):
    dataset_id = await create_dataset(client, MEASUREMENTS)

    question = "PRIVATE-QUESTION"

    use_provider(ScriptedProvider(*[DATA_RANGE] * 4))
    assert (await ask(client, dataset_id, question=question)).status_code == 502
    text = logged()
    assert "Question failed: stage=limits error=ModelCallsUsedUpError" in text
    assert_nothing_private(text)

    async def think() -> None:
        await asyncio.sleep(30)

    use_provider(ScriptedProvider(TextAnswer("Late"), on_call=think))
    use_deadline(0.2)
    assert (await ask(client, dataset_id, question=question)).status_code == 504
    text = logged()
    assert "Question failed: stage=timeout error=LLMTimeoutError" in text
    assert_nothing_private(text)


@pytest.mark.anyio
async def test_malformed_http_is_not_quoted_in_the_logs(
    client: AsyncClient, use_provider: UseProvider, logged: Callable[[], str]
):
    async def answer(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"PRIVATE-BODY\r\n\r\n")
        await writer.drain()
        writer.close()

    dataset_id = await create_dataset(client, MEASUREMENTS)
    # Real HTTP, because the client library quotes what it cannot parse.
    async with await asyncio.start_server(answer, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        use_provider(
            OllamaProvider(
                base_url=f"http://127.0.0.1:{port}", model="any", thinking=True
            )
        )
        response = await ask(client, dataset_id, question="PRIVATE-QUESTION")

    assert response.status_code == 503
    text = logged()
    assert "reason=RemoteProtocolError" in text
    assert_nothing_private(text)
