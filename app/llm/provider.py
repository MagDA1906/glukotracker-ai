"""What the application needs from a language model, whoever provides it."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    # JSON Schema of the arguments.
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolRequest:
    """A tool the model wants to run. Nothing in it has been validated."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class SystemMessage:
    content: str


@dataclass(frozen=True)
class UserMessage:
    content: str


@dataclass(frozen=True)
class ToolResultMessage:
    tool_name: str
    content: str


@dataclass(frozen=True)
class TextAnswer:
    """Also a message, when repeated back to the model."""

    text: str


@dataclass(frozen=True)
class ToolRequests:
    """Tools the model wants to run. Also a message, when repeated back to it."""

    requests: tuple[ToolRequest, ...]
    # The thinking that led to the requests. It is only for the model itself, which
    # would otherwise start anew after every tool: never show or log it.
    thinking: str | None = field(default=None, repr=False)


Message = SystemMessage | UserMessage | TextAnswer | ToolRequests | ToolResultMessage
LLMResult = TextAnswer | ToolRequests


class LLMError(Exception):
    """No answer from the model. It says where that failed, for the logs."""

    message: ClassVar[str]
    stage: ClassVar[str]

    def __init__(self, reason: str) -> None:
        """The reason is logged, so it must not quote what was sent or received."""
        super().__init__(self.message)
        self.reason = reason


class LLMUnavailableError(LLMError):
    message = "Language model is unavailable"
    stage = "connection"


class LLMTimeoutError(LLMError):
    message = "Language model did not answer in time"
    stage = "timeout"


class LLMResponseError(LLMError):
    """The model answered, but the answer cannot be used."""

    message = "Language model gave no usable answer"
    stage = "response parsing"


class LLMProvider(Protocol):
    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
        """Return the model's next step: a text answer or tool requests.

        Raises LLMUnavailableError, LLMTimeoutError or LLMResponseError. The caller
        limits the time by cancelling the call, so no own limit or retry is needed.
        """
        ...
