"""A scripted language model for tests of the assistant."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from app.llm.provider import LLMProvider, LLMResult, Message, ToolDefinition

# Writes its result from what the provider is given.
Writer = Callable[[Sequence[Message]], LLMResult]


class ScriptedProvider:
    """Returns or raises the scripted results in order and keeps what it was given."""

    def __init__(
        self,
        *script: LLMResult | Exception | Writer,
        on_call: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.script = list(script)
        self.on_call = on_call
        self.calls: list[tuple[list[Message], list[ToolDefinition]]] = []

    async def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition]
    ) -> LLMResult:
        # Copied, because the assistant may extend the same list afterwards.
        self.calls.append((list(messages), list(tools)))
        if self.on_call is not None:
            await self.on_call()

        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages) if callable(step) else step


class UseProvider(Protocol):
    """Makes the API use this provider and returns it."""

    def __call__[P: LLMProvider](self, provider: P) -> P: ...


class UseDeadline(Protocol):
    """Makes the API stop a question after this many seconds."""

    def __call__(self, seconds: float) -> None: ...


class UseNow(Protocol):
    """Makes the assistant take this moment for now."""

    def __call__(self, now: str) -> None: ...
