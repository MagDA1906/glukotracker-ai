import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, MockTransport, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.llm.ollama import OllamaProvider
from app.llm.provider import (
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)
from tests.llm import ScriptedProvider, UseProvider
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
    assert [tool.name for tool in tools] == ["get_dataset_data_range"]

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


@pytest.mark.anyio
async def test_model_receives_no_identifiers_names_or_glucose_values(
    connection: AsyncConnection, use_provider: UseProvider
):
    user_id = await insert_user(connection)
    provider = use_provider(ScriptedProvider(DATA_RANGE, TextAnswer("Done")))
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

    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json() == {"detail": "Dataset not found"}
    assert provider.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "status_code", "detail"),
    [
        (LLMUnavailableError(), 503, "Language model is unavailable"),
        (LLMTimeoutError(), 504, "Language model did not answer in time"),
        (LLMResponseError(), 502, "Language model gave no usable answer"),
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


@pytest.mark.anyio
@pytest.mark.parametrize(
    "request_",
    [
        ToolRequest("drop_dataset", {}),
        ToolRequest("get_dataset_data_range", {"dataset_id": "another"}),
    ],
    ids=["unknown tool", "unexpected argument"],
)
async def test_invalid_tool_request_ends_the_question(
    client: AsyncClient, use_provider: UseProvider, request_: ToolRequest
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(ToolRequests((request_,)), TextAnswer("Done")))

    response = await ask(client, dataset_id)

    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}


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


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("last_body", "status_code"),
    [
        ({"message": {"content": "PRIVATE-ANSWER"}, "done": True}, 200),
        ({"message": "PRIVATE-ANSWER"}, 502),
    ],
    ids=["success", "failure"],
)
async def test_nothing_private_is_logged(
    client: AsyncClient,
    use_provider: UseProvider,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    last_body: dict[str, Any],
    status_code: int,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    call = {"function": {"name": "get_dataset_data_range", "arguments": {}}}
    bodies = [
        {
            "message": {"tool_calls": [call], "thinking": "PRIVATE-THOUGHT"},
            "done": True,
        },
        last_body,
    ]
    use_provider(
        OllamaProvider(
            base_url="http://ollama.test",
            model="qwen3.5:4b",
            thinking=True,
            deadline=5,
            transport=MockTransport(lambda request: Response(200, json=bodies.pop(0))),
        )
    )
    caplog.set_level(logging.DEBUG)

    response = await ask(client, dataset_id, question="PRIVATE-QUESTION")

    assert response.status_code == status_code
    assert "PRIVATE-THOUGHT" not in response.text
    output = capfd.readouterr()
    logged = caplog.text + output.out + output.err
    # The request to the model is logged by httpx, so logging was captured.
    assert "http://ollama.test/api/chat" in logged
    assert "PRIVATE" not in logged
    assert "2026-11-01" not in logged
