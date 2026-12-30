import asyncio
import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import (
    LLMError,
    LLMProvider,
    LLMTimeoutError,
    Message,
    SystemMessage,
    TextAnswer,
    ToolResultMessage,
    UserMessage,
)
from app.services.analytics.data_range import DataRange
from app.services.analytics.service import AnalyticsService
from app.services.analytics.statistics import GlucoseStatistics, calculate_statistics
from app.services.analytics.time_in_range import TargetRange, TimeInRangeStatistics
from app.services.assistant.cleaning import clean
from app.services.assistant.errors import (
    ExplanationError,
    ModelCallsUsedUpError,
    NoResultError,
)
from app.services.assistant.explanations import find_violations, insert_values
from app.services.assistant.facts import Run, build_facts, describe_facts
from app.services.assistant.filters import (
    names_unsupported_filter,
    word_refusal,
)
from app.services.assistant.instructions import (
    build_correction,
    build_instructions,
    build_request_for_tools,
)
from app.services.assistant.periods import (
    Interval,
    Period,
    PeriodError,
    compute_interval,
)
from app.services.assistant.questions import QuestionError, read_question
from app.services.assistant.replies import word_question_error
from app.services.assistant.text import is_russian
from app.services.assistant.tools import (
    DATA_RANGE_TOOL,
    STATISTICS_TOOL,
    TIME_IN_RANGE_TOOL,
    TOOL_DEFINITIONS,
    DataRangeRequest,
    PeriodResult,
    PeriodStatistics,
    PeriodTimeInRange,
    RejectedRequestsError,
    RequestedPeriod,
    StatisticsRequest,
    TimeInRangeRequest,
    ToolCall,
    ValidRequest,
    describe_arguments,
    describe_data_range,
    describe_statistics,
    describe_time_in_range,
    reports_unsupported_filter,
    validate_requests,
)

logger = logging.getLogger(__name__)

MAX_MODEL_CALLS = 4
MAX_TOOL_CALLS = 8


@dataclass(frozen=True)
class AssistantAnswer:
    answer: str
    tool_calls: list[ToolCall]


@dataclass(frozen=True)
class _Rejection:
    """Why an answer cannot be returned, for the model and if it stays so."""

    error: LLMError
    correction: str


class AssistantService:
    def __init__(
        self,
        session: AsyncSession,
        analytics: AnalyticsService,
        provider: LLMProvider,
        deadline: float,
    ):
        # The session that analytics reads with: its transactions are opened here.
        self.session = session
        self.analytics = analytics
        self.provider = provider
        # Seconds for the whole question: every model call and every tool.
        self.deadline = deadline

    async def ask(
        self, *, dataset_id: UUID, user_id: UUID, question: str, timezone: ZoneInfo
    ) -> AssistantAnswer:
        started = time.monotonic()
        try:
            answer = await self._answer_in_time(
                dataset_id=dataset_id,
                user_id=user_id,
                question=question,
                timezone=timezone,
            )
        except LLMError as error:
            logger.warning(
                "Question failed: stage=%s error=%s reason=%s duration=%.2fs",
                error.stage,
                type(error).__name__,
                error.reason,
                time.monotonic() - started,
            )
            raise

        logger.info("Question answered: duration=%.2fs", time.monotonic() - started)
        return answer

    async def _answer_in_time(
        self, *, dataset_id: UUID, user_id: UUID, question: str, timezone: ZoneInfo
    ) -> AssistantAnswer:
        try:
            async with asyncio.timeout(self.deadline) as deadline:
                return await self._answer(
                    dataset_id=dataset_id,
                    user_id=user_id,
                    question=question,
                    timezone=timezone,
                )
        except Exception:
            # An interrupted query can end with an error of the database instead.
            if deadline.expired():
                raise LLMTimeoutError("deadline exceeded") from None
            raise

    async def _answer(
        self, *, dataset_id: UUID, user_id: UUID, question: str, timezone: ZoneInfo
    ) -> AssistantAnswer:
        now = datetime.now(UTC)
        # Also checks the ownership, before the model is contacted.
        data_range = await self._get_data_range(dataset_id=dataset_id, user_id=user_id)

        if names_unsupported_filter(question):
            return self._decline_filter(question)

        try:
            scope = read_question(question)
            periods = [
                RequestedPeriod(
                    period,
                    compute_interval(
                        period, now=now, timezone=timezone, data_range=data_range
                    ),
                )
                for period in scope.periods
            ]
        except (QuestionError, PeriodError) as error:
            # Without the message: words of the question could be in it.
            logger.info("Question declined: reason=%s", type(error).__name__)
            return AssistantAnswer(
                answer=word_question_error(error, question), tool_calls=[]
            )

        russian = is_russian(question)
        messages: list[Message] = [
            SystemMessage(
                build_instructions(
                    asked=scope.asked, periods=scope.periods, russian=russian
                )
            ),
            UserMessage(question),
        ]
        tool_calls: list[ToolCall] = []
        # The same results, with the requests that they are for.
        runs: list[Run] = []
        # Filled by the tools that run.
        earlier: list[PeriodResult] = []
        corrected = False

        for call in range(1, MAX_MODEL_CALLS + 1):
            reply = await self.provider.complete(messages, TOOL_DEFINITIONS)

            if isinstance(reply, TextAnswer):
                answer = _finish(
                    reply.text, runs, periods=scope.periods, russian=russian
                )
                if isinstance(answer, str):
                    return AssistantAnswer(answer=answer, tool_calls=tool_calls)
                if corrected or call == MAX_MODEL_CALLS:
                    raise answer.error

                corrected = True
                messages += [reply, UserMessage(answer.correction)]
                continue

            if reports_unsupported_filter(reply.requests):
                return self._decline_filter(question)

            # Results of the last call could not be given to the model any more.
            if call == MAX_MODEL_CALLS:
                break

            messages.append(reply)

            try:
                valid_requests = validate_requests(
                    reply.requests,
                    allowance=MAX_TOOL_CALLS - len(tool_calls),
                    periods=periods,
                    target_range=scope.target_range,
                    asked=scope.asked.values,
                    is_first=not tool_calls,
                )
            except RejectedRequestsError as rejection:
                errors = rejection.errors
                # Without the names: the model could have put anything there.
                logger.warning("Tool requests rejected: count=%d", len(errors))
                messages.extend(
                    ToolResultMessage(request.name, json.dumps({"error": error}))
                    for request, error in zip(reply.requests, errors, strict=True)
                )
                continue

            for request, wanted in zip(reply.requests, valid_requests, strict=True):
                own_runs: list[Run] = []
                for run in wanted:
                    started = time.monotonic()
                    tool_call = await self._run(
                        run,
                        dataset_id=dataset_id,
                        user_id=user_id,
                        timezone=timezone,
                        earlier=earlier,
                    )
                    logger.info(
                        "Tool finished: name=%s duration=%.2fs",
                        tool_call.name,
                        time.monotonic() - started,
                    )
                    tool_calls.append(tool_call)
                    own_runs.append((run, tool_call.result))

                runs += own_runs
                # The model gets the meaning of the results, never a value.
                facts = build_facts(own_runs, periods=scope.periods, russian=russian)
                messages.append(
                    ToolResultMessage(
                        request.name,
                        json.dumps(describe_facts(facts), ensure_ascii=False),
                    )
                )

        raise ModelCallsUsedUpError("no model calls left")

    def _decline_filter(self, question: str) -> AssistantAnswer:
        """Refuse without any results, also of tools that ran before.

        They are not about what the question asked for.
        """
        logger.info("Unsupported filter declined")
        return AssistantAnswer(answer=word_refusal(question), tool_calls=[])

    async def _run(
        self,
        request: ValidRequest,
        *,
        dataset_id: UUID,
        user_id: UUID,
        timezone: ZoneInfo,
        earlier: list[PeriodResult],
    ) -> ToolCall:
        """Run the tool. Its result is compared with the earlier and added to them."""
        match request:
            case DataRangeRequest():
                data_range = await self._get_data_range(
                    dataset_id=dataset_id, user_id=user_id
                )
                return ToolCall(
                    name=DATA_RANGE_TOOL.name,
                    arguments={},
                    result=describe_data_range(data_range, timezone),
                )
            case StatisticsRequest(requested=requested):
                interval = requested.interval
                statistics = await self._get_statistics(
                    interval, dataset_id=dataset_id, user_id=user_id
                )
                current = PeriodStatistics(interval, statistics)
                result = describe_statistics(
                    current,
                    timezone,
                    earlier=[e for e in earlier if isinstance(e, PeriodStatistics)],
                )
                earlier.append(current)
                return ToolCall(
                    name=STATISTICS_TOOL.name,
                    arguments=describe_arguments(request, timezone),
                    result=result,
                )
            case TimeInRangeRequest(requested=requested, target_range=target_range):
                interval = requested.interval
                time_in_range = PeriodTimeInRange(
                    interval,
                    target_range,
                    await self._get_time_in_range(
                        interval,
                        target_range,
                        dataset_id=dataset_id,
                        user_id=user_id,
                    ),
                )
                result = describe_time_in_range(
                    time_in_range,
                    timezone,
                    earlier=[e for e in earlier if isinstance(e, PeriodTimeInRange)],
                )
                earlier.append(time_in_range)
                return ToolCall(
                    name=TIME_IN_RANGE_TOOL.name,
                    arguments=describe_arguments(request, timezone),
                    result=result,
                )

    async def _get_statistics(
        self, interval: Interval | None, *, dataset_id: UUID, user_id: UUID
    ) -> GlucoseStatistics:
        if interval is None:
            return calculate_statistics([])

        async with self.session.begin():
            return await self.analytics.get_statistics(
                dataset_id=dataset_id,
                user_id=user_id,
                start=interval.start,
                end=interval.end,
            )

    async def _get_time_in_range(
        self,
        interval: Interval | None,
        target_range: TargetRange,
        *,
        dataset_id: UUID,
        user_id: UUID,
    ) -> TimeInRangeStatistics | None:
        """Return None if the period has no duration, such as today at 00:00."""
        if interval is None or interval.start >= interval.end:
            return None

        async with self.session.begin():
            return await self.analytics.get_time_in_range(
                dataset_id=dataset_id,
                user_id=user_id,
                start=interval.start,
                end=interval.end,
                lower_bound=target_range.lower_bound,
                upper_bound=target_range.upper_bound,
            )

    async def _get_data_range(self, *, dataset_id: UUID, user_id: UUID) -> DataRange:
        # A short transaction, so that no connection is held between model calls.
        async with self.session.begin():
            return await self.analytics.get_data_range(
                dataset_id=dataset_id, user_id=user_id
            )


def _finish(
    text: str, runs: Sequence[Run], *, periods: Sequence[Period], russian: bool
) -> str | _Rejection:
    """Check what the model wrote, and put the values into it."""
    if not runs:
        # Every question that is understood needs a result.
        logger.warning("Answer rejected: no tool result")
        return _Rejection(NoResultError("no tool ran"), build_request_for_tools())

    facts = build_facts(runs, periods=periods, russian=russian)
    text = clean(text, facts, periods=periods, russian=russian)
    violations = find_violations(text, facts, periods=periods, russian=russian)
    if not violations:
        return insert_values(text, facts)

    # Without the text: it can have words of the question.
    logger.warning(
        "Answer rejected: rules=%s count=%d",
        violations.names,
        len(violations.messages),
    )
    return _Rejection(
        ExplanationError(f"broken rules: {violations.names}"),
        build_correction(violations.messages),
    )
