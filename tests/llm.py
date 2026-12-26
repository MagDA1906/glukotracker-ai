"""A scripted language model for tests of the assistant."""

from collections.abc import Awaitable, Callable, Sequence

from app.llm.provider import LLMResult, Message, ToolDefinition


class ScriptedProvider:
    """Returns or raises the scripted results in order and keeps what it was given."""

    def __init__(
        self,
        *script: LLMResult | Exception,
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
        return step


UseProvider = Callable[[ScriptedProvider], ScriptedProvider]
