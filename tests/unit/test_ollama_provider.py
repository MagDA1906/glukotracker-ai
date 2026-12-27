"""OllamaProvider over mocked HTTP.

The response bodies are shortened recordings of Ollama 0.40 with qwen3.5:4b.
"""

import json
from collections.abc import Callable, Generator
from http.server import BaseHTTPRequestHandler
from math import nan
from socketserver import TCPServer
from threading import Thread
from typing import Any

import httpx
import pytest

from app.llm.ollama import OllamaProvider
from app.llm.provider import (
    LLMResponseError,
    LLMUnavailableError,
    SystemMessage,
    TextAnswer,
    ToolDefinition,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)

TOOL = ToolDefinition("get_dataset_data_range", "Get times", {"type": "object"})
QUESTION = [UserMessage("What period?")]


def body(message: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "model": "qwen3.5:4b",
        "created_at": "2026-12-26T08:42:09.245488Z",
        "message": {"role": "assistant", "content": ""} | message,
        "done": True,
        "done_reason": "stop",
        "eval_count": 99,
    } | changes


TEXT = body({"content": "From 1 November.", "thinking": "Secret thoughts"})
CALL = {
    "id": "call_hlwehpiz",
    "function": {"index": 0, "name": "get_dataset_data_range", "arguments": {}},
}


def provider(handler: Callable[[httpx.Request], Any]) -> OllamaProvider:
    return OllamaProvider(
        base_url="http://ollama.test:11434",
        model="qwen3.5:4b",
        thinking=True,
        transport=httpx.MockTransport(handler),
    )


def answering(content: Any, status_code: int = 200) -> OllamaProvider:
    return provider(lambda request: httpx.Response(status_code, json=content))


@pytest.mark.anyio
async def test_request_has_the_shape_ollama_expects() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=TEXT)

    await provider(handler).complete(
        [
            SystemMessage("Be brief"),
            UserMessage("Что в данных?"),
            ToolRequests((ToolRequest("get_dataset_data_range", {}),)),
            ToolResultMessage("get_dataset_data_range", '{"measurement_count": 3}'),
        ],
        [TOOL],
    )

    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "http://ollama.test:11434/api/chat"
    sent = json.loads(request.content)
    context_size = sent["options"].pop("num_ctx")
    assert context_size >= 4096
    assert sent == {
        "model": "qwen3.5:4b",
        "stream": False,
        "think": True,
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": "Be brief"},
            {"role": "user", "content": "Что в данных?"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "get_dataset_data_range", "arguments": {}}}
                ],
            },
            {
                "role": "tool",
                "tool_name": "get_dataset_data_range",
                "content": '{"measurement_count": 3}',
            },
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_dataset_data_range",
                    "description": "Get times",
                    "parameters": {"type": "object"},
                },
            }
        ],
    }


@pytest.mark.anyio
async def test_text_is_returned_without_the_thinking():
    result = await answering(TEXT).complete(QUESTION, [TOOL])

    assert result == TextAnswer("From 1 November.")


@pytest.mark.anyio
async def test_model_gets_its_thinking_back_with_its_tool_requests() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200, json=body({"thinking": "Secret thoughts", "tool_calls": [CALL]})
        )

    ollama = provider(handler)
    requests = await ollama.complete(QUESTION, [TOOL])
    assert isinstance(requests, ToolRequests)
    await ollama.complete([*QUESTION, requests], [TOOL])

    assert sent[1]["messages"][1] == {
        "role": "assistant",
        "content": "",
        "thinking": "Secret thoughts",
        "tool_calls": [
            {"function": {"name": "get_dataset_data_range", "arguments": {}}}
        ],
    }
    # So that it cannot get into logs by accident.
    assert "Secret" not in repr(requests)


@pytest.mark.anyio
async def test_model_gets_its_answer_back_to_correct_it() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=body({"content": "Corrected"}))

    await provider(handler).complete(
        [*QUESTION, TextAnswer("Wrong"), UserMessage("Again, please.")], [TOOL]
    )

    assert sent[0]["messages"][-2:] == [
        {"role": "assistant", "content": "Wrong"},
        {"role": "user", "content": "Again, please."},
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("content", ["", "Let me check."])
async def test_tool_requests_win_over_text(content: str):
    response = body({"content": content, "tool_calls": [CALL]})

    result = await answering(response).complete(QUESTION, [TOOL])

    assert result == ToolRequests((ToolRequest("get_dataset_data_range", {}),))


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "content"),
    [
        (404, {"error": "model 'qwen3.5:4b' not found"}),
        (400, {"error": '"qwen3.5:4b" does not support thinking'}),
        (500, {"error": "llama runner process has terminated"}),
        (500, {"error": 'Post "http://127.0.0.1:52100/completion": EOF'}),
        (500, {"error": None}),
        (500, ["XML syntax error"]),
        (502, {"error": "XML syntax error on line 1: unexpected EOF"}),
        (302, {}),
    ],
)
async def test_error_status_means_unavailable(status_code: int, content: Any):
    with pytest.raises(LLMUnavailableError):
        await answering(content, status_code).complete(QUESTION, [TOOL])


@pytest.mark.anyio
async def test_error_status_without_json_means_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"XML syntax error\xff")

    with pytest.raises(LLMUnavailableError):
        await provider(handler).complete(QUESTION, [TOOL])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error",
    [
        # Recorded with qwen3.5:4b.
        "XML syntax error on line 12: element <function> closed by </parameter>",
        # The others are what the parsers of Qwen models in Ollama 0.40 can return.
        "expected element type <function> but have <tool>",
        "EOF",
        "failed to parse JSON: unexpected end of JSON input",
        "invalid character '}' looking for beginning of value",
        "unexpected end of JSON input",
        "empty function name",
        "json: cannot unmarshal string into Go value of type parsers.call",
    ],
)
async def test_tool_request_that_ollama_cannot_parse_is_unusable(error: str):
    # The model is available, but Ollama reports this with the status of a failure.
    with pytest.raises(LLMResponseError) as raised:
        await answering({"error": error}, 500).complete(QUESTION, [TOOL])

    # The error of the parser can quote what the model wrote.
    assert raised.value.reason == "malformed tool request"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("no route"),
        httpx.RemoteProtocolError("disconnected"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_connection_failure_means_unavailable(error: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(LLMUnavailableError):
        await provider(handler).complete(QUESTION, [TOOL])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content",
    [
        b"<html>private text</html>",
        b"\xff\xfe",
        b"[]",
        b"{}",
        json.dumps(body({"content": ""})).encode(),
        json.dumps(body({"content": " \n"})).encode(),
        json.dumps(body({"content": "### The Weaver"}, done_reason="length")).encode(),
        json.dumps(body({"tool_calls": [CALL]}, done_reason="length")).encode(),
        json.dumps(body({"content": "From"}, done=False)).encode(),
        # What Ollama returns if the model stops inside a tool request.
        json.dumps(
            body({"content": "Let me check.<tool_call>\n<function=get_statistics>"})
        ).encode(),
        json.dumps(body({"tool_calls": [{"function": {}}]})).encode(),
        json.dumps(
            body({"tool_calls": [{"function": {"name": "x", "arguments": {"n": nan}}}]})
        ).encode(),
    ],
    ids=[
        "not JSON",
        "not UTF-8",
        "not an object",
        "no message",
        "empty",
        "blank",
        "truncated text",
        "truncated tool request",
        "unfinished",
        "unfinished tool request in the text",
        "malformed tool request",
        "argument that JSON cannot express",
    ],
)
async def test_unusable_response(content: bytes):
    with pytest.raises(LLMResponseError) as raised:
        await provider(lambda request: httpx.Response(200, content=content)).complete(
            QUESTION, [TOOL]
        )

    # A chained parsing error would carry the response text into tracebacks.
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__ or raised.value.__context__ is None


@pytest.mark.anyio
async def test_corrupt_compressed_response_is_unusable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            stream=httpx.ByteStream(b"not gzip"),
        )

    with pytest.raises(LLMResponseError):
        await provider(handler).complete(QUESTION, [TOOL])


@pytest.fixture
def local_server() -> Generator[str, None, None]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            content = json.dumps(TEXT).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    # Unlike HTTPServer, it does not look up its host name, which can be slow.
    with TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.anyio
async def test_proxy_settings_of_the_system_are_ignored(
    local_server: str, monkeypatch: pytest.MonkeyPatch
):
    # Nothing listens on port 1, so a request through this proxy would fail.
    for name in ["HTTP_PROXY", "ALL_PROXY"]:
        monkeypatch.setenv(name, "http://127.0.0.1:1")
        monkeypatch.setenv(name.lower(), "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    ollama = OllamaProvider(base_url=local_server, model="qwen3.5:4b", thinking=True)

    assert await ollama.complete(QUESTION, [TOOL]) == TextAnswer("From 1 November.")
