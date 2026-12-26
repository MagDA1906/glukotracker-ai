import asyncio
from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.llm.provider import (
    LLMResponseError,
    LLMResult,
    LLMTimeoutError,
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

# Tokens for the whole exchange, thinking included. Ollama's own default depends
# on the machine, and it silently drops the beginning of a longer exchange.
CONTEXT_SIZE = 8192

# An unreachable server is reported as unavailable long before the deadline.
CONNECT_TIMEOUT_SECONDS = 5


class _Function(BaseModel):
    name: str
    arguments: dict[str, Any]


class _ToolCall(BaseModel):
    function: _Function


class _Message(BaseModel):
    content: str = ""
    tool_calls: list[_ToolCall] = []


class _ChatResponse(BaseModel):
    message: _Message
    done: bool
    done_reason: str | None = None


class OllamaProvider:
    """LLMProvider for a model served by Ollama. Creating it connects to nothing."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        thinking: bool,
        deadline: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url
        self.model = model
        self.thinking = thinking
        self.deadline = deadline
        self.transport = transport

    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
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

        return _to_result(content)

    async def _chat(self, payload: dict[str, Any]) -> bytes:
        try:
            # The timeouts of httpx limit single reads, not the whole call.
            async with (
                asyncio.timeout(self.deadline),
                httpx.AsyncClient(
                    base_url=self.base_url,
                    # Questions must not go through a proxy of the system.
                    trust_env=False,
                    timeout=httpx.Timeout(None, connect=CONNECT_TIMEOUT_SECONDS),
                    transport=self.transport,
                ) as client,
            ):
                response = await client.post("/api/chat", json=payload)
        except TimeoutError:
            raise LLMTimeoutError from None
        except httpx.DecodingError:
            raise LLMResponseError from None
        except httpx.HTTPError as error:
            raise LLMUnavailableError from error

        if not response.is_success:
            raise LLMUnavailableError

        return response.content


def _to_ollama_message(message: Message) -> dict[str, Any]:
    match message:
        case SystemMessage(content):
            return {"role": "system", "content": content}
        case UserMessage(content):
            return {"role": "user", "content": content}
        case ToolRequests(requests):
            return {
                "role": "assistant",
                "content": "",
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


def _to_result(content: bytes) -> LLMResult:
    try:
        response = _ChatResponse.model_validate_json(content)
    except ValidationError:
        # The original error quotes the response, which must not reach the logs.
        raise LLMResponseError from None

    if not response.done or response.done_reason == "length":
        raise LLMResponseError

    message = response.message
    # Text next to tool requests is a comment, not the answer.
    if message.tool_calls:
        return ToolRequests(
            tuple(
                ToolRequest(call.function.name, call.function.arguments)
                for call in message.tool_calls
            )
        )

    if not message.content.strip():
        raise LLMResponseError

    return TextAnswer(message.content)
