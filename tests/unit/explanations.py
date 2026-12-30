"""Facts of a question with made-up results, for tests of what is said about them."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.analytics.data_range import DataRange
from app.services.analytics.statistics import GlucoseStatistics
from app.services.analytics.time_in_range import TimeInRangeStatistics
from app.services.assistant.cleaning import clean
from app.services.assistant.explanations import Rule, find_violations
from app.services.assistant.facts import Fact, Run, build_facts
from app.services.assistant.periods import Period, compute_interval
from app.services.assistant.questions import read_question
from app.services.assistant.text import is_russian
from app.services.assistant.tools import (
    DataRangeRequest,
    PeriodStatistics,
    PeriodTimeInRange,
    RequestedPeriod,
    StatisticsRequest,
    TimeInRangeRequest,
    describe_data_range,
    describe_statistics,
    describe_time_in_range,
)
from app.services.assistant.values import RangePart, RangeUnit, Statistic

# A Tuesday.
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
DATA_RANGE = DataRange(
    datetime(2025, 11, 1, 10, tzinfo=UTC), datetime(2026, 12, 15, 11, 55, tzinfo=UTC), 9
)


def glucose(
    mean: str = "7.3", minimum: str = "4.1", maximum: str = "12.8", count: int = 8640
) -> GlucoseStatistics:
    return GlucoseStatistics(Decimal(mean), Decimal(minimum), Decimal(maximum), count)


def times(
    inside: float = 90, below: float = 10, above: float = 44, period: float = 150
) -> TimeInRangeStatistics:
    """All of them in hours."""
    return TimeInRangeStatistics(
        in_range_duration=timedelta(hours=inside),
        below_range_duration=timedelta(hours=below),
        above_range_duration=timedelta(hours=above),
        valid_duration=timedelta(hours=inside + below + above),
        tir_percentage=None,
        period_duration=timedelta(hours=period),
        measurement_count=1728,
    )


# The first period has the higher mean and the lower time in range.
STATISTICS = (glucose(), glucose("6.9", "3.8", "11.0", 200))
TIMES = (times(), times(inside=17, below=1, above=2))


def facts_of(
    question: str,
    *,
    statistics: tuple[GlucoseStatistics, ...] = STATISTICS,
    time_in_range: tuple[TimeInRangeStatistics | None, ...] = TIMES,
    data_range: DataRange = DATA_RANGE,
    now: datetime = NOW,
    timezone: str = "UTC",
) -> dict[str, Fact]:
    """Give the facts of what the question asks for, as the service does."""
    scope = read_question(question)
    zone = ZoneInfo(timezone)
    asked = scope.asked.values
    values = tuple(value for value in Statistic if value in asked.statistics)
    parts = tuple(p for p in RangePart if any(p in x for x in asked.time_in_range))
    units = tuple(u for u in RangeUnit if any(u in x for x in asked.time_in_range))
    runs: list[Run] = []
    if asked.data_range:
        runs.append((DataRangeRequest(), describe_data_range(data_range, zone)))

    earlier_statistics: list[PeriodStatistics] = []
    earlier_times: list[PeriodTimeInRange] = []
    for index, period in enumerate(scope.periods):
        interval = compute_interval(
            period, now=now, timezone=zone, data_range=data_range
        )
        requested = RequestedPeriod(period, interval)
        if values:
            of_period = PeriodStatistics(interval, statistics[index % 2])
            result = describe_statistics(of_period, zone, earlier=earlier_statistics)
            earlier_statistics.append(of_period)
            runs.append((StatisticsRequest(requested, values), result))
        if parts:
            in_range = PeriodTimeInRange(
                interval, scope.target_range, time_in_range[index % 2]
            )
            result = describe_time_in_range(in_range, zone, earlier=earlier_times)
            earlier_times.append(in_range)
            runs.append(
                (
                    TimeInRangeRequest(requested, scope.target_range, parts, units),
                    result,
                )
            )

    return build_facts(runs, periods=scope.periods, russian=is_russian(question))


def cleaned(question: str, answer: str, facts: dict[str, Fact]) -> str:
    return clean(
        answer, facts, periods=periods_of(question), russian=is_russian(question)
    )


def periods_of(question: str) -> tuple[Period, ...]:
    return read_question(question).periods


def broken(question: str, answer: str, facts: dict[str, Fact]) -> set[Rule]:
    return set(messages(question, answer, facts))


def messages(
    question: str, answer: str, facts: dict[str, Fact]
) -> dict[Rule, list[str]]:
    return find_violations(
        cleaned(question, answer, facts),
        facts,
        periods=periods_of(question),
        russian=is_russian(question),
    ).found
