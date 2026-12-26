import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import (
    LLMProvider,
    LLMResponseError,
    Message,
    SystemMessage,
    TextAnswer,
    ToolResultMessage,
    UserMessage,
)
from app.services.analytics.data_range import DataRange
from app.services.analytics.service import AnalyticsService
from app.services.assistant.instructions import build_instructions
from app.services.assistant.tools import (
    TOOL_DEFINITIONS,
    describe_data_range,
    is_valid_tool_request,
)

MAX_MODEL_CALLS = 4


@dataclass(frozen=True)
class ToolCall:
    """A tool that ran, with the arguments that were actually used."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


@dataclass(frozen=True)
class AssistantAnswer:
    answer: str
    tool_calls: list[ToolCall]


class AssistantService:
    def __init__(
        self,
        session: AsyncSession,
        analytics: AnalyticsService,
        provider: LLMProvider,
    ):
        # The session that analytics reads with: its transactions are opened here.
        self.session = session
        self.analytics = analytics
        self.provider = provider

    async def ask(
        self, *, dataset_id: UUID, user_id: UUID, question: str, timezone: ZoneInfo
    ) -> AssistantAnswer:
        now = datetime.now(UTC)
        # Also checks the ownership, before the model is contacted.
        data_range = await self._get_data_range(dataset_id=dataset_id, user_id=user_id)

        messages: list[Message] = [
            SystemMessage(
                build_instructions(now=now, timezone=timezone, data_range=data_range)
            ),
            UserMessage(question),
        ]
        tool_calls: list[ToolCall] = []

        for call in range(1, MAX_MODEL_CALLS + 1):
            reply = await self.provider.complete(messages, TOOL_DEFINITIONS)

            if isinstance(reply, TextAnswer):
                return AssistantAnswer(answer=reply.text, tool_calls=tool_calls)

            # Results of the last call could not be given to the model any more.
            if call == MAX_MODEL_CALLS or not all(
                map(is_valid_tool_request, reply.requests)
            ):
                break

            messages.append(reply)
            for request in reply.requests:
                result = describe_data_range(
                    await self._get_data_range(dataset_id=dataset_id, user_id=user_id),
                    timezone,
                )
                tool_calls.append(ToolCall(request.name, {}, result))
                messages.append(ToolResultMessage(request.name, json.dumps(result)))

        raise LLMResponseError

    async def _get_data_range(self, *, dataset_id: UUID, user_id: UUID) -> DataRange:
        # A short transaction, so that no connection is held between model calls.
        async with self.session.begin():
            return await self.analytics.get_data_range(
                dataset_id=dataset_id, user_id=user_id
            )
