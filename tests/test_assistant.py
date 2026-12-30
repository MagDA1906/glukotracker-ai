import asyncio
import json
import re
from collections.abc import Callable
from typing import Any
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
    TextAnswer,
    ToolRequests,
    UserMessage,
)
from tests.assistant import (
    DATASETS,
    analyze,
    ask,
    create_dataset,
    decline,
    explain,
)
from tests.llm import ScriptedProvider, UseDeadline, UseProvider
from tests.users import api_client, insert_user

MEASUREMENTS = [
    {"measured_at": "2026-11-03T08:00:00Z", "value": "7.31"},
    {"measured_at": "2026-11-01T06:30:00Z", "value": "4.17"},
    {"measured_at": "2026-12-05T21:15:00Z", "value": "11.83"},
]


def ollama(handler: Callable[[Request], Any]) -> OllamaProvider:
    return OllamaProvider(
        base_url="http://ollama.test",
        model="qwen3.5:4b",
        thinking=True,
        transport=MockTransport(handler),
    )


ANALYZE = analyze()


@pytest.mark.anyio
async def test_model_receives_no_identifiers_names_or_glucose_values(
    connection: AsyncConnection, use_provider: UseProvider
):
    user_id = await insert_user(connection)
    provider = use_provider(ScriptedProvider(ANALYZE, explain))
    async with api_client(user_id) as client:
        dataset_id = await create_dataset(client, MEASUREMENTS, name="Ada's sensor")
        response = await ask(client, dataset_id)
        assert response.status_code == 200
        assert len(response.json()["tool_calls"]) == 1

    given = repr(provider.calls)
    # The email of a test User contains the User id.
    for secret in [dataset_id, str(user_id), "example.com", "Ada's sensor"]:
        assert secret not in given
    # An identifier could also be given in another form.
    assert UUID(dataset_id).hex not in given
    assert user_id.hex not in given
    for measurement in MEASUREMENTS:
        assert measurement["value"] not in given
        assert measurement["measured_at"][:10] not in given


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
    provider = use_provider(ScriptedProvider(decline()))
    question = "sugar " * 166 + "mean"

    response = await ask(client, dataset_id, question=f"  {question}  ")

    assert response.status_code == 200
    assert provider.calls[0][0][1] == UserMessage(question)
    assert len(question) == 1000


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
    use_provider(ScriptedProvider(ANALYZE, error))

    response = await ask(client, dataset_id)

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}


@pytest.mark.anyio
async def test_fourth_model_call_can_still_answer(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(
        ScriptedProvider(analyze("today"), ANALYZE, TextAnswer("Good."), explain)
    )

    response = await ask(client, dataset_id)

    assert response.status_code == 200
    assert len(response.json()["tool_calls"]) == 1
    assert len(provider.calls) == 4


@pytest.mark.anyio
async def test_there_is_no_fifth_model_call(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(
        ScriptedProvider(analyze("today"), ANALYZE, *[TextAnswer("Good.")] * 2, explain)
    )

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
        ScriptedProvider(
            analyze("today"), ANALYZE, TextAnswer("Good."), explain, on_call=think
        )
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
    dataset_id = await create_dataset(client, MEASUREMENTS)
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
        ScriptedProvider(ANALYZE, TextAnswer("Late"), on_call=slow_down)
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

    use_provider(ScriptedProvider(ANALYZE, explain, on_call=look))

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


ANALYZE_ALL_DATA = ollama_call(
    "analyze_period",
    metric="average",
    metric_words="average",
    period={"kind": "all_data"},
)


@pytest.mark.anyio
async def test_model_gets_its_thinking_back_between_the_calls_of_a_question(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    bodies = [
        ANALYZE_ALL_DATA,
        ollama_body({"content": "There are {too_few} for {period}, too few."}),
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


PRIVATE_QUESTION = "PRIVATE-WORD: my average in November 2025?"
ANALYZE_NOVEMBER = ollama_call(
    "analyze_period",
    metric="average",
    metric_words="average",
    period={"kind": "month", "month": 11, "year": 2025},
)


def assert_nothing_private(text: str) -> None:
    # The request to the API is logged by httpx, so logging was captured.
    assert "/ask" in text
    assert "PRIVATE" not in text
    assert "November" not in text
    assert "2025-11" not in text
    # The Data Range is a result as well.
    assert "2026-11-01" not in text
    assert "2026-12-05" not in text


@pytest.mark.anyio
async def test_logs_of_an_answer_show_the_work_and_nothing_private(
    client: AsyncClient, use_provider: UseProvider, logged: Callable[[], str]
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    bodies = [
        ollama_call("PRIVATE-TOOL"),
        ANALYZE_NOVEMBER,
        ollama_body({"content": "PRIVATE-ANSWER"}),
        ollama_body(
            {"content": "In November ({period}) there are {too_few}, too few."}
        ),
    ]
    use_provider(ollama(lambda request: Response(200, json=bodies.pop(0))))

    response = await ask(client, dataset_id, question=PRIVATE_QUESTION)

    assert response.status_code == 200
    assert "PRIVATE" not in response.text
    text = logged()
    assert_nothing_private(text)
    model_call = r"Model call finished: duration=\d+\.\d+s "
    tokens = "prompt_tokens=512 output_tokens=34"
    assert len(re.findall(model_call + tokens, text)) == 4
    assert text.count("Choice rejected: invalid request") == 1
    assert text.count("Answer rejected: rules=") == 1
    tool = r"Tool finished: name=analyze_period duration=\d+\.\d+s"
    assert len(re.findall(tool, text)) == 1
    assert re.search(r"Question answered: duration=\d+\.\d+s", text)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "script", "reason"),
    [
        ("PRIVATE-WORD since November", [], "NotUnderstoodError"),
        ("PRIVATE-WORD in November 2099", [], "PeriodError"),
        ("PRIVATE-WORD in October and November", [], "SeveralPeriodsError"),
        ("PRIVATE-WORD at night", [], "PartOfTimeError"),
        ("PRIVATE-WORD above 8", [], "OwnLimitsError"),
        (PRIVATE_QUESTION, [decline("medical")], "medical"),
        (PRIVATE_QUESTION, [ANALYZE] * 2, "unclear_period"),
    ],
)
async def test_logs_of_a_declined_question_have_only_the_reason(
    client: AsyncClient,
    use_provider: UseProvider,
    logged: Callable[[], str],
    question: str,
    script: list[ToolRequests],
    reason: str,
):
    dataset_id = await create_dataset(client)
    use_provider(ScriptedProvider(*script))

    assert (await ask(client, dataset_id, question=question)).status_code == 200

    text = logged()
    assert_nothing_private(text)
    assert f"Question declined: reason={reason}\n" in text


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
            return Response(200, json=ANALYZE_NOVEMBER)
        return failure(request)

    use_provider(ollama(handler))

    response = await ask(client, dataset_id, question=PRIVATE_QUESTION)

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
async def test_logs_name_the_stage_when_time_runs_out_or_no_tool_is_requested(
    client: AsyncClient,
    use_provider: UseProvider,
    use_deadline: UseDeadline,
    logged: Callable[[], str],
):
    dataset_id = await create_dataset(client, MEASUREMENTS)

    question = PRIVATE_QUESTION

    use_provider(ScriptedProvider(*[TextAnswer("PRIVATE-ANSWER")] * 2))
    assert (await ask(client, dataset_id, question=question)).status_code == 502
    text = logged()
    assert "Question failed: stage=tools error=NoChoiceError" in text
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
        response = await ask(client, dataset_id, question=PRIVATE_QUESTION)

    assert response.status_code == 503
    text = logged()
    assert "reason=RemoteProtocolError" in text
    assert_nothing_private(text)
