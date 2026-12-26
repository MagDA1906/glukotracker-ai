"""What the application needs from a language model, whoever provides it."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol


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
    text: str


@dataclass(frozen=True)
class ToolRequests:
    """Tools the model wants to run. Also a message, when repeated back to it."""

    requests: tuple[ToolRequest, ...]


Message = SystemMessage | UserMessage | ToolRequests | ToolResultMessage
LLMResult = TextAnswer | ToolRequests


class LLMUnavailableError(Exception):
    def __init__(self) -> None:
        super().__init__("Language model is unavailable")


class LLMTimeoutError(Exception):
    def __init__(self) -> None:
        super().__init__("Language model did not answer in time")


class LLMResponseError(Exception):
    """The model answered, but the answer cannot be used."""

    def __init__(self) -> None:
        super().__init__("Language model gave no usable answer")


class LLMProvider(Protocol):
    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
        """Return the model's next step: a text answer or tool requests.

        Raises LLMUnavailableError, LLMTimeoutError or LLMResponseError.
        """
        ...
