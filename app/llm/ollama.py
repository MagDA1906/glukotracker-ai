import json
import logging
import re
import time
from collections.abc import Sequence
from typing import Annotated, Any

import httpx
from pydantic import AfterValidator, BaseModel, ValidationError

from app.llm.provider import (
    LLMResponseError,
    LLMResult,
    LLMUnavailableError,
    Message,
    SystemMessage,
    TextAnswer,
    ToolDefinition,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
    UserMessage,
)

logger = logging.getLogger(__name__)

# Tokens for the whole exchange, thinking included. Ollama's own default depends
# on the machine, and it silently drops the beginning of a longer exchange.
CONTEXT_SIZE = 8192

# An unreachable server is reported as unavailable long before the deadline.
CONNECT_TIMEOUT_SECONDS = 5

# Ollama parses the tool requests of a model itself. If that fails, it answers 500,
# as for its own failures, and only the text of the error tells them apart. These
# are the errors of its parsers for Qwen models, mostly those of the XML and JSON
# decoders of Go. Other families of models can have their own.
MALFORMED_TOOL_REQUEST = re.compile(
    r"XML syntax error|expected element type <|EOF$"
    r"|failed to parse JSON: |invalid character |unexpected end of JSON input"
    r"|json: cannot unmarshal |empty function name$"
)
# Ollama returns a tool request that the model did not finish as text. Like the
# errors above, the tag is that of Qwen models.
TOOL_REQUEST_TAG = "<tool_call>"


def _require_json(arguments: dict[str, Any]) -> dict[str, Any]:
    # The parser accepts NaN and Infinity, but they could not be sent back.
    json.dumps(arguments, allow_nan=False)
    return arguments


class _Function(BaseModel):
    name: str
    arguments: Annotated[dict[str, Any], AfterValidator(_require_json)]


class _ToolCall(BaseModel):
    function: _Function


class _Message(BaseModel):
    content: str = ""
    thinking: str | None = None
    tool_calls: list[_ToolCall] = []


class _ChatResponse(BaseModel):
    message: _Message
    done: bool
    done_reason: str | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class _ErrorResponse(BaseModel):
    error: str


class OllamaProvider:
    """LLMProvider for a model served by Ollama. Creating it connects to nothing."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        thinking: bool,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url
        self.model = model
        self.thinking = thinking
        self.transport = transport

    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
        started = time.monotonic()
        content = await self._chat(
            {
                "model": self.model,
                "stream": False,
                "think": self.thinking,
                "options": {"temperature": 0, "num_ctx": CONTEXT_SIZE},
                "messages": [_to_ollama_message(message) for message in messages],
                "tools": [_to_ollama_tool(tool) for tool in tools],
            }
        )

        response = _parse(content)
        # Before the result is checked: the counts help to explain a truncated one.
        logger.info(
            "Model call finished: duration=%.2fs prompt_tokens=%s output_tokens=%s",
            time.monotonic() - started,
            response.prompt_eval_count,
            response.eval_count,
        )

        return _to_result(response)

    async def _chat(self, payload: dict[str, Any]) -> bytes:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                # Questions must not go through a proxy of the system.
                trust_env=False,
                # The caller limits the whole call.
                timeout=httpx.Timeout(None, connect=CONNECT_TIMEOUT_SECONDS),
                transport=self.transport,
            ) as client:
                response = await client.post("/api/chat", json=payload)
        # Messages of these errors can quote the response, so only the type is kept.
        except httpx.DecodingError as error:
            raise LLMResponseError(type(error).__name__) from None
        except httpx.HTTPError as error:
            raise LLMUnavailableError(type(error).__name__) from None

        if _is_malformed_tool_request(response):
            raise LLMResponseError("malformed tool request")
        if not response.is_success:
            raise LLMUnavailableError(f"HTTP {response.status_code}")

        return response.content


def _to_ollama_message(message: Message) -> dict[str, Any]:
    match message:
        case SystemMessage(content):
            return {"role": "system", "content": content}
        case UserMessage(content):
            return {"role": "user", "content": content}
        case TextAnswer(text):
            return {"role": "assistant", "content": text}
        case ToolRequests(requests, thinking):
            return {
                "role": "assistant",
                "content": "",
                **({"thinking": thinking} if thinking else {}),
                "tool_calls": [
                    {"function": {"name": item.name, "arguments": item.arguments}}
                    for item in requests
                ],
            }
        case ToolResultMessage(tool_name, content):
            return {"role": "tool", "tool_name": tool_name, "content": content}


def _to_ollama_tool(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def _is_malformed_tool_request(response: httpx.Response) -> bool:
    if response.status_code != httpx.codes.INTERNAL_SERVER_ERROR:
        return False

    try:
        error = _ErrorResponse.model_validate_json(response.content).error
    except ValidationError:
        return False

    return MALFORMED_TOOL_REQUEST.match(error) is not None


def _parse(content: bytes) -> _ChatResponse:
    try:
        return _ChatResponse.model_validate_json(content)
    except ValidationError as error:
        # The original error quotes the response, which must not reach the logs.
        raise LLMResponseError(type(error).__name__) from None


def _to_result(response: _ChatResponse) -> LLMResult:
    if not response.done or response.done_reason == "length":
        raise LLMResponseError("truncated")

    message = response.message
    # Text next to tool requests is a comment, not the answer.
    if message.tool_calls:
        return ToolRequests(
            tuple(
                ToolRequest(call.function.name, call.function.arguments)
                for call in message.tool_calls
            ),
            thinking=message.thinking,
        )

    if not message.content.strip():
        raise LLMResponseError("empty")
    if TOOL_REQUEST_TAG in message.content:
        raise LLMResponseError("malformed tool request")

    return TextAnswer(message.content)
