import asyncio
import json
import logging
import time
from collections.abc import Callable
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
from app.services.analytics.statistics import calculate_statistics
from app.services.analytics.time_in_range import TargetRange
from app.services.assistant.cleaning import clean
from app.services.assistant.errors import ExplanationError, NoChoiceError
from app.services.assistant.explanations import find_violations, insert_values
from app.services.assistant.facts import Facts, build_facts, describe_facts
from app.services.assistant.instructions import (
    NO_TOOL_CALLED,
    PERIOD_DOES_NOT_FIT,
    REPEATED_REQUEST,
    build_correction,
    build_instructions,
)
from app.services.assistant.periods import (
    Interval,
    Period,
    PeriodError,
    compute_interval,
)
from app.services.assistant.questions import QuestionError, read_period
from app.services.assistant.replies import word_question_error, word_refusal
from app.services.assistant.text import is_russian
from app.services.assistant.tools import (
    ANALYZE_TOOL,
    TOOL_DEFINITIONS,
    Analysis,
    DeclineReason,
    Metric,
    NotShownError,
    RequestError,
    ToolCall,
    describe_arguments,
    describe_average,
    describe_count,
    read_choice,
)

logger = logging.getLogger(__name__)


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
        russian = is_russian(question)
        # Also checks the ownership, before the model is contacted.
        data_range = await self._get_data_range(dataset_id=dataset_id, user_id=user_id)

        def compute(period: Period) -> Interval | None:
            return compute_interval(
                period, now=now, timezone=timezone, data_range=data_range
            )

        try:
            period = read_period(question)
            interval = compute(period)
        except (QuestionError, PeriodError) as error:
            # Without the message: words of the question could be in it.
            return _decline(
                type(error).__name__, word_question_error(error, russian=russian)
            )

        messages: list[Message] = [
            SystemMessage(build_instructions(russian=russian)),
            UserMessage(question),
        ]

        def fits(chosen: Analysis) -> bool:
            """Tell whether both readings of the period have the same bounds."""
            try:
                return chosen.period is not None and compute(chosen.period) == interval
            except PeriodError:
                return False

        choice = await self._choose(messages, question, fits)
        if isinstance(choice, DeclineReason):
            return _decline(choice.value, word_refusal(choice, russian=russian))

        tool_call = await self._analyze(
            choice.metric,
            period,
            interval,
            dataset_id=dataset_id,
            user_id=user_id,
            timezone=timezone,
        )
        facts = build_facts(
            tool_call.result,
            period=period,
            unfinished=interval is not None and interval.unfinished,
            russian=russian,
        )
        # The model gets the meaning of the result, never a value.
        messages.append(
            ToolResultMessage(
                tool_call.name, json.dumps(describe_facts(facts), ensure_ascii=False)
            )
        )
        answer = await self._explain(messages, facts, period=period, russian=russian)
        return AssistantAnswer(answer=answer, tool_calls=[tool_call])

    async def _choose(
        self,
        messages: list[Message],
        question: str,
        fits: Callable[[Analysis], bool],
    ) -> Analysis | DeclineReason:
        """Let the model choose what to calculate, and once more if it does not fit.

        The request for the analysis is added to the messages.
        """
        for is_last in (False, True):
            reply = await self.provider.complete(messages, TOOL_DEFINITIONS)
            if isinstance(reply, TextAnswer):
                logger.warning("Choice rejected: no tool requested")
                if is_last:
                    raise NoChoiceError("no tool requested")
                messages += [reply, UserMessage(NO_TOOL_CALLED)]
                continue

            messages.append(reply)
            try:
                choice = read_choice(reply.requests, question)
            except RequestError as error:
                # Without the names: the model could have put anything there.
                logger.warning("Choice rejected: invalid request")
                if is_last and isinstance(error, NotShownError):
                    return DeclineReason.OTHER_CALCULATION
                if is_last:
                    raise NoChoiceError("invalid request") from None
                correction = str(error)
            else:
                if isinstance(choice, DeclineReason) or fits(choice):
                    return choice
                logger.info("Choice rejected: another period")
                if is_last:
                    return DeclineReason.UNCLEAR_PERIOD
                correction = PERIOD_DOES_NOT_FIT

            messages.extend(
                ToolResultMessage(request.name, json.dumps({"error": correction}))
                for request in reply.requests
            )

        raise AssertionError("The last attempt returns or raises.")

    async def _explain(
        self,
        messages: list[Message],
        facts: Facts,
        *,
        period: Period,
        russian: bool,
    ) -> str:
        """Let the model explain the facts, and once more if it breaks a rule."""
        for is_last in (False, True):
            reply = await self.provider.complete(messages, TOOL_DEFINITIONS)
            messages.append(reply)
            if not isinstance(reply, TextAnswer):
                logger.warning("Answer rejected: another tool request")
                if is_last:
                    raise ExplanationError("another tool request")
                messages.extend(
                    ToolResultMessage(
                        request.name, json.dumps({"error": REPEATED_REQUEST})
                    )
                    for request in reply.requests
                )
                continue

            text = clean(reply.text, facts, period=period, russian=russian)
            violations = find_violations(text, facts, period=period, russian=russian)
            if not violations:
                return insert_values(text, facts)

            # Without the text: it can have words of the question.
            logger.warning(
                "Answer rejected: rules=%s count=%d",
                violations.names,
                len(violations.messages),
            )
            if is_last:
                raise ExplanationError(f"broken rules: {violations.names}")
            messages.append(UserMessage(build_correction(violations.messages)))

        raise AssertionError("The last attempt returns or raises.")

    async def _analyze(
        self,
        metric: Metric,
        period: Period,
        interval: Interval | None,
        *,
        dataset_id: UUID,
        user_id: UUID,
        timezone: ZoneInfo,
    ) -> ToolCall:
        """Calculate the metric.

        The number of measurements needs no Coverage and no least number of them: both
        are about how reliable an average is.
        """
        started = time.monotonic()
        statistics = calculate_statistics([])
        coverage = None
        # A period without any duration, such as today at 00:00, has no data.
        if interval is not None and interval.start < interval.end:
            async with self.session.begin():
                statistics = await self.analytics.get_statistics(
                    dataset_id=dataset_id,
                    user_id=user_id,
                    start=interval.start,
                    end=interval.end,
                )
                if metric is Metric.AVERAGE:
                    target_range = TargetRange()
                    time_in_range = await self.analytics.get_time_in_range(
                        dataset_id=dataset_id,
                        user_id=user_id,
                        start=interval.start,
                        end=interval.end,
                        # The Coverage does not depend on them.
                        lower_bound=target_range.lower_bound,
                        upper_bound=target_range.upper_bound,
                    )
                    coverage = time_in_range.coverage_percentage

        if metric is Metric.MEASUREMENT_COUNT:
            result = describe_count(
                interval=interval, count=statistics.count, timezone=timezone
            )
        else:
            result = describe_average(
                interval=interval,
                average=statistics.mean,
                count=statistics.count,
                coverage=coverage,
                timezone=timezone,
            )
        tool_call = ToolCall(
            name=ANALYZE_TOOL.name,
            arguments=describe_arguments(metric, period, interval, timezone),
            result=result,
        )
        logger.info(
            "Tool finished: name=%s duration=%.2fs",
            tool_call.name,
            time.monotonic() - started,
        )
        return tool_call

    async def _get_data_range(self, *, dataset_id: UUID, user_id: UUID) -> DataRange:
        # A short transaction, so that no connection is held between model calls.
        async with self.session.begin():
            return await self.analytics.get_data_range(
                dataset_id=dataset_id, user_id=user_id
            )


def _decline(reason: str, answer: str) -> AssistantAnswer:
    """Refuse or ask back, without any result."""
    logger.info("Question declined: reason=%s", reason)
    return AssistantAnswer(answer=answer, tool_calls=[])
