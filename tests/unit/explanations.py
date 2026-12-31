"""Facts of a question with a made-up result, for tests of what is said about them."""

from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.analytics.data_range import DataRange
from app.services.assistant.cleaning import clean
from app.services.assistant.explanations import Rule, find_violations
from app.services.assistant.facts import Fact, build_facts
from app.services.assistant.periods import compute_interval
from app.services.assistant.questions import read_period
from app.services.assistant.text import is_russian
from app.services.assistant.tools import Metric, describe_average, describe_count

# A Tuesday.
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
DATA_RANGE = DataRange(
    datetime(2025, 11, 1, 10, tzinfo=UTC), datetime(2026, 12, 15, 11, 55, tzinfo=UTC), 9
)


def facts_of(
    question: str,
    metric: Metric = Metric.AVERAGE,
    *,
    average: str = "7.3",
    count: int = 8640,
    coverage: str = "96",
    now: datetime = NOW,
    timezone: str = "UTC",
) -> dict[str, Fact]:
    """Give the facts of the period of the question, as the service does."""
    period = read_period(question)
    zone = ZoneInfo(timezone)
    interval = compute_interval(period, now=now, timezone=zone, data_range=DATA_RANGE)
    if metric is Metric.MEASUREMENT_COUNT:
        result = describe_count(interval=interval, count=count, timezone=zone)
    else:
        result = describe_average(
            interval=interval,
            average=Decimal(average),
            count=count,
            coverage=Decimal(coverage),
            timezone=zone,
        )
    return build_facts(
        result,
        period=period,
        unfinished=interval is not None and interval.unfinished,
        russian=is_russian(question),
    )


def cleaned(question: str, answer: str, facts: dict[str, Fact]) -> str:
    return clean(
        answer, facts, period=read_period(question), russian=is_russian(question)
    )


def broken(question: str, answer: str, facts: dict[str, Fact]) -> set[Rule]:
    return set(messages(question, answer, facts))


def messages(
    question: str, answer: str, facts: dict[str, Fact]
) -> dict[Rule, list[str]]:
    return find_violations(
        cleaned(question, answer, facts),
        facts,
        period=read_period(question),
        russian=is_russian(question),
    ).found
