"""The model chooses the tools and values, and the backend checks this choice."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from app.llm.provider import (
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    UserMessage,
)
from tests.assistant import (
    DATA_RANGE,
    ask,
    create_dataset,
    errors_given,
    explain,
    statistics,
    time_in_range,
    together,
)
from tests.llm import ScriptedProvider, UseProvider

MEASUREMENTS = [
    {"measured_at": f"2025-{month}-10T0{hour}:00:00Z", "value": value}
    for month, values in [
        ("10", ["5.00", "6.00", "7.00", "8.00"]),
        ("11", ["5.00", "8.00", "9.00", "11.00"]),
    ]
    for hour, value in enumerate(values)
]
IN_NOVEMBER = "in November 2025"
IN_PERCENTAGE = time_in_range(["in_range"], ["percentage"])


@pytest.mark.anyio
async def test_values_of_the_question_are_chosen_by_the_model(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(
        ScriptedProvider(
            together(
                statistics("maximum", "mean"),
                time_in_range(["above_range"], ["percentage", "duration"]),
            ),
            explain,
        )
    )

    response = await ask(
        client,
        dataset_id,
        question=(
            "My average, maximum and time above 8 in hours and in percent"
            f" {IN_NOVEMBER}"
        ),
    )

    assert response.status_code == 200
    of_statistics, of_time_in_range = response.json()["tool_calls"]
    bounds = {
        "start": "2025-11-01T00:00:00+00:00",
        "end": "2025-12-01T00:00:00+00:00",
    }
    november = {"period": "month", "month": 11, "year": 2025}
    # In a fixed order, whatever the order of the request.
    assert of_statistics["arguments"] == {
        **november,
        "values": ["mean", "maximum"],
        **bounds,
    }
    assert of_time_in_range["arguments"] == {
        **november,
        "parts": ["above_range"],
        "units": ["percentage", "duration"],
        "lower_bound": 3.9,
        "upper_bound": 8.0,
        **bounds,
    }
    # The results stay complete.
    assert of_statistics["result"]["minimum"] == 5.0
    assert "in_range_percentage" in of_time_in_range["result"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "period", "chosen", "named", "right"),
    [
        (
            "My average",
            IN_NOVEMBER,
            statistics("maximum"),
            ["does not ask for: maximum.", "you did not request: mean."],
            statistics("mean"),
        ),
        (
            "My average",
            IN_NOVEMBER,
            statistics("mean", "maximum"),
            ["does not ask for: maximum."],
            statistics("mean"),
        ),
        (
            "My average",
            IN_NOVEMBER,
            IN_PERCENTAGE,
            ["does not ask for: in_range as percentage.", "you did not request: mean."],
            statistics("mean"),
        ),
        (
            "Lowest and highest glucose",
            IN_NOVEMBER,
            statistics("minimum"),
            ["you did not request: maximum."],
            statistics("minimum", "maximum"),
        ),
        (
            "Какой средний сахар и время выше 8",
            "в ноябре 2025",
            statistics("mean"),
            [
                "you did not request: above_range as percentage.",
                "Parts of the time come from get_time_in_range.",
            ],
            together(
                statistics("mean"), time_in_range(["above_range"], ["percentage"])
            ),
        ),
        # Another unit and another part of the time.
        (
            "How many hours was I in range",
            IN_NOVEMBER,
            IN_PERCENTAGE,
            [
                "does not ask for: in_range as percentage.",
                "you did not request: in_range as duration.",
            ],
            time_in_range(["in_range"], ["duration"]),
        ),
        (
            "Сколько процентов времени я был вне диапазона",
            "в ноябре 2025",
            time_in_range(["above_range"], ["percentage"]),
            ["you did not request: below_range as percentage."],
            time_in_range(["below_range", "above_range"], ["percentage"]),
        ),
        (
            "How many measurements do I have",
            IN_NOVEMBER,
            DATA_RANGE,
            [
                "does not ask for: the Data Range.",
                "you did not request: measurement_count.",
            ],
            statistics("measurement_count"),
        ),
    ],
)
async def test_choice_that_does_not_fit_the_question_never_runs(
    client: AsyncClient,
    use_provider: UseProvider,
    question: str,
    period: str,
    chosen: ToolRequests,
    named: list[str],
    right: ToolRequests,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(chosen, right, explain))

    response = await ask(client, dataset_id, question=f"{question} {period}?")

    assert response.status_code == 200
    [error] = errors_given(provider.calls[1][0])
    for text in named:
        assert text in error
    # Only the right one ran.
    ran = [call["name"] for call in response.json()["tool_calls"]]
    assert ran == [request.name for request in right.requests]


@pytest.mark.anyio
async def test_nothing_runs_if_only_one_of_the_requests_fits(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(
            together(statistics("mean"), IN_PERCENTAGE), statistics("mean"), explain
        )
    )

    response = await ask(client, dataset_id, question=f"My average {IN_NOVEMBER}")

    not_run, error = errors_given(provider.calls[1][0])
    assert "not run" in not_run
    assert "does not ask for: in_range as percentage." in error
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["arguments"]["values"] == ["mean"]


SUMMARY = together(
    statistics("mean", "minimum", "maximum"),
    time_in_range(["in_range", "below_range", "above_range"], ["percentage"]),
)
SHORT_SUMMARY = together(statistics("mean"), IN_PERCENTAGE)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "summary", "others"),
    [
        (
            "Какой был сахар в ноябре 2025?",
            SUMMARY,
            [
                statistics("mean", "minimum", "maximum"),
                SHORT_SUMMARY,
                together(SUMMARY, statistics("measurement_count")),
            ],
        ),
        (
            "Compare October 2025 and November 2025",
            SHORT_SUMMARY,
            [statistics("mean"), SUMMARY],
        ),
    ],
    ids=["one period", "two periods"],
)
async def test_general_question_gets_only_the_fixed_summary(
    client: AsyncClient,
    use_provider: UseProvider,
    question: str,
    summary: ToolRequests,
    others: list[ToolRequests],
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    for other in others:
        provider = use_provider(ScriptedProvider(other, summary, explain))

        response = await ask(client, dataset_id, question=question)

        errors = errors_given(provider.calls[1][0])
        assert all(errors)
        # Statistics and Time in Range for every period, and nothing of the first try.
        calls = response.json()["tool_calls"]
        assert len(calls) == 2 * question.count("2025")
        for call in calls:
            [request] = [r for r in summary.requests if r.name == call["name"]]
            assert call["arguments"].items() >= request.arguments.items()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "told"),
    [
        (
            "Какой был сахар в ноябре 2025?",
            "names no value. Request exactly this summary, both in one step:"
            " get_statistics with values mean, minimum, maximum; get_time_in_range with"
            " parts in_range, below_range, above_range and units percentage.",
        ),
        (
            "Compare October 2025 and November 2025",
            "names no value. Request exactly this summary, both in one step:"
            " get_statistics with values mean; get_time_in_range with parts in_range"
            " and units percentage.",
        ),
        # The choice is left to the model.
        ("My average in November 2025", "names what it asks for."),
        ("How long was I in range in November 2025", "names what it asks for."),
        # Its words cannot tell it that percentages are used then.
        (
            "My average and time above 8 in November 2025",
            "names what it asks for, but no unit for the time: use percentage alone.",
        ),
    ],
)
async def test_model_is_told_the_summary_but_not_the_values_of_a_question(
    client: AsyncClient, use_provider: UseProvider, question: str, told: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(DATA_RANGE, *[DATA_RANGE] * 3))

    await ask(client, dataset_id, question=question)

    instructions = provider.calls[0][0][0]
    assert isinstance(instructions, SystemMessage)
    [line] = [line for line in instructions.content.splitlines() if "Values of" in line]
    assert line == f"Values of the question: it {told}"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "request_",
    [
        ToolRequest("get_statistics", {}),
        ToolRequest("get_statistics", {"values": []}),
        ToolRequest("get_statistics", {"values": "mean"}),
        ToolRequest("get_statistics", {"values": ["median"]}),
        ToolRequest("get_statistics", {"values": ["mean"], "period": "all_data"}),
        ToolRequest("get_statistics", {"values": ["mean"], "month": 11}),
        ToolRequest("get_time_in_range", {"parts": ["in_range"]}),
        ToolRequest(
            "get_time_in_range",
            {"parts": ["in_range"], "units": ["percentage"], "upper_bound": 8},
        ),
    ],
    ids=repr,
)
async def test_arguments_can_only_name_the_known_values(
    client: AsyncClient, use_provider: UseProvider, request_: ToolRequest
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(ToolRequests((request_,)), statistics("mean"), explain)
    )

    response = await ask(client, dataset_id, question=f"My average {IN_NOVEMBER}")

    [error] = errors_given(provider.calls[1][0])
    assert "Invalid arguments" in error
    assert "cannot be changed" in error
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["arguments"]["month"] == 11


@pytest.mark.anyio
async def test_values_can_be_requested_again_but_no_others(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(
            SHORT_SUMMARY, statistics("mean"), statistics("maximum"), explain
        )
    )

    response = await ask(
        client, dataset_id, question=f"My average and time in range {IN_NOVEMBER}"
    )

    # The time in range is there already.
    assert [call["name"] for call in response.json()["tool_calls"]] == [
        "get_statistics",
        "get_time_in_range",
        "get_statistics",
    ]
    [error] = errors_given(provider.calls[3][0][-2:])
    assert "does not ask for: maximum." in error
    assert "also asks" not in error


CLAIM = TextAnswer("I have run the tools, and everything is fine.")


@pytest.mark.anyio
async def test_text_without_a_result_is_given_back_once(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(CLAIM, statistics("mean"), explain))

    response = await ask(client, dataset_id, question=f"My average {IN_NOVEMBER}")

    assert response.status_code == 200
    assert "the average was 8.3 mmol/L" in response.json()["answer"]
    assert len(response.json()["tool_calls"]) == 1
    rejected, correction = provider.calls[1][0][-2:]
    assert rejected == CLAIM
    assert isinstance(correction, UserMessage)
    assert "without a result" in correction.content


@pytest.mark.anyio
@pytest.mark.parametrize(
    "script",
    [
        [CLAIM, CLAIM],
        # Rejected requests have no result either.
        [CLAIM, statistics("maximum"), CLAIM],
        [statistics("maximum")] * 3 + [CLAIM],
    ],
    ids=["twice", "after a rejected request", "in the last model call"],
)
async def test_text_without_a_result_is_never_returned(
    client: AsyncClient,
    use_provider: UseProvider,
    logged: Callable[[], str],
    script: list[Any],
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(*script, explain))

    response = await ask(client, dataset_id, question=f"My average {IN_NOVEMBER}")

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == len(script)
    text = logged()
    assert "Answer rejected: no tool result" in text
    assert "Question failed: stage=tools error=NoResultError" in text
    assert "everything is fine" not in text


@pytest.mark.anyio
async def test_only_one_correction_is_given_for_both_kinds_of_wrong_answers(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(CLAIM, statistics("mean"), TextAnswer("It is 99.9."), explain)
    )

    response = await ask(client, dataset_id, question=f"My average {IN_NOVEMBER}")

    assert response.status_code == 502
    assert len(provider.calls) == 3
