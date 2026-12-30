"""The tools the model may request, and the results that the client gets."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.llm.provider import ToolDefinition, ToolRequest
from app.services.analytics.data_range import DataRange
from app.services.analytics.statistics import (
    ComparedValues,
    GlucoseStatistics,
    compare_statistics,
)
from app.services.analytics.time_in_range import (
    TargetRange,
    TimeInRangeStatistics,
    compare_time_in_range,
)
from app.services.assistant.periods import Interval, Period
from app.services.assistant.values import RangePart, RangeUnit, Statistic, Values

# Fewer would reveal single values. It lowers that risk but does not remove it.
MIN_MEASUREMENTS = 4
# Percent of the period. With less Coverage the answer has to mention it.
LOW_COVERAGE = 70

_WHOLE_PERIODS_ONLY = (
    " Never call it if the question is about only some of the time in a period:"
    " values for the whole period would be misleading. Call"
    " report_unsupported_filter instead."
)

_NO_ARGUMENTS = {"type": "object", "properties": {}, "additionalProperties": False}
_PERIODS_OF_THE_QUESTION = (
    " The periods are already taken from the question and are no argument, and the"
    " result has every one of them. If there are two, it compares them as well."
)
_PARTS_NOTE = " Parts of the time come from get_time_in_range."
_ONLY_ASKED_FOR = "Exactly those that the question asks for, no others."


# The model misread periods, and nothing in its answers showed it. So it can name
# neither a period nor a limit: the backend reads them from the question.
class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _StatisticsArguments(_Arguments):
    values: list[Statistic] = Field(min_length=1)


class _TimeInRangeArguments(_Arguments):
    parts: list[RangePart] = Field(min_length=1)
    units: list[RangeUnit] = Field(min_length=1)


def _describe_parameters(**arguments: tuple[type[StrEnum], str]) -> dict[str, Any]:
    """Every argument is a list of names, and none can be left out."""
    return {
        "type": "object",
        "properties": {
            name: {
                "type": "array",
                "items": {"type": "string", "enum": [item.value for item in names]},
                "minItems": 1,
                "description": description,
            }
            for name, (names, description) in arguments.items()
        },
        "required": list(arguments),
        "additionalProperties": False,
    }


DATA_RANGE_TOOL = ToolDefinition(
    name="get_dataset_data_range",
    description=(
        "Get the times of the first and the last glucose measurement"
        " and the number of measurements. It takes no arguments. Call it only if the"
        " question asks which period the data covers."
    ),
    parameters=_NO_ARGUMENTS,
)

STATISTICS_TOOL = ToolDefinition(
    name="get_statistics",
    description=(
        "Get the mean, minimum and maximum glucose in mmol/L and the number of"
        " measurements."
        f"{_PERIODS_OF_THE_QUESTION}{_WHOLE_PERIODS_ONLY}"
    ),
    parameters=_describe_parameters(
        values=(
            Statistic,
            f"{_ONLY_ASKED_FOR} mean is the average, minimum the lowest and maximum the"
            " highest glucose.",
        )
    ),
)

TIME_IN_RANGE_TOOL = ToolDefinition(
    name="get_time_in_range",
    description=(
        "Get how long glucose was in, below and above the target range, in percent and"
        " in hours and minutes."
        f"{_PERIODS_OF_THE_QUESTION}"
        " So are the limits of the target range, and those are no argument either."
        f"{_WHOLE_PERIODS_ONLY}"
    ),
    parameters=_describe_parameters(
        parts=(
            RangePart,
            f"{_ONLY_ASKED_FOR} The time outside the target range is both below_range"
            " and above_range.",
        ),
        units=(
            RangeUnit,
            "duration only for how long, how much time or how many hours. percentage"
            " for percent, a share or how often, and alone if the question names no"
            " unit, such as: time in range, time above 8. Both only if it names both.",
        ),
    ),
)

# It never runs: requesting it ends the work with tools. The real model tends to
# request some tool even after it has decided to decline, so it needs one for that.
UNSUPPORTED_FILTER_TOOL = ToolDefinition(
    name="report_unsupported_filter",
    description=(
        "Call this, and no other tool, if the question is about only some of the time"
        " in a period: a part of the day, clock times, some days of the week or the"
        " time of an activity. Not for the last hours, which are a whole period. It"
        " takes no arguments."
    ),
    parameters=_NO_ARGUMENTS,
)

TOOL_DEFINITIONS = (
    UNSUPPORTED_FILTER_TOOL,
    DATA_RANGE_TOOL,
    STATISTICS_TOOL,
    TIME_IN_RANGE_TOOL,
)


@dataclass(frozen=True)
class DataRangeRequest:
    """A valid request for the Data Range."""


@dataclass(frozen=True)
class RequestedPeriod:
    """A period of the question, with its bounds."""

    period: Period
    # None if there is no data that the period could cover.
    interval: Interval | None

    @property
    def unfinished(self) -> bool:
        return self.interval is not None and self.interval.unfinished


@dataclass(frozen=True)
class StatisticsRequest:
    """A valid request for statistics of one period."""

    requested: RequestedPeriod
    values: tuple[Statistic, ...]


@dataclass(frozen=True)
class TimeInRangeRequest:
    """A valid request for Time in Range of one period."""

    requested: RequestedPeriod
    target_range: TargetRange
    parts: tuple[RangePart, ...]
    units: tuple[RangeUnit, ...]


@dataclass(frozen=True)
class PeriodStatistics:
    """Exact values, so that differences are not calculated from rounded ones."""

    interval: Interval | None
    statistics: GlucoseStatistics


@dataclass(frozen=True)
class PeriodTimeInRange:
    """Exact values, like those of PeriodStatistics."""

    interval: Interval | None
    target_range: TargetRange
    # None if the period has no duration.
    statistics: TimeInRangeStatistics | None


PeriodResult = PeriodStatistics | PeriodTimeInRange
ValidRequest = DataRangeRequest | StatisticsRequest | TimeInRangeRequest


@dataclass(frozen=True)
class ToolCall:
    """A tool that ran, with the arguments that were actually used."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class RejectedRequestsError(Exception):
    """None of the requests may run. There is one error for each of them."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("Tool requests rejected")
        self.errors = errors


class _RequestError(ValueError):
    """Explains to the model what is wrong with its request."""


def reports_unsupported_filter(requests: Sequence[ToolRequest]) -> bool:
    # Whatever the arguments are: a mistake in them does not make the filter work.
    return any(request.name == UNSUPPORTED_FILTER_TOOL.name for request in requests)


def validate_requests(
    requests: Sequence[ToolRequest],
    *,
    allowance: int,
    periods: Sequence[RequestedPeriod],
    target_range: TargetRange,
    asked: Values,
    is_first: bool,
) -> list[list[ValidRequest]]:
    """Return what to run for each request, or raise RejectedRequestsError.

    A request for a period runs for all of them, so that none can be left out. The
    first requests that run have to choose everything that is asked for, and none can
    choose anything else.
    """
    valid: list[list[ValidRequest]] = []
    errors: list[str | None] = []
    chosen = Values()
    for request in requests:
        try:
            runs, values = _validate(request, periods, target_range)
        except _RequestError as error:
            errors.append(str(error))
            continue

        valid.append(runs)
        chosen |= values
        needless = values - asked
        errors.append(
            f"The question does not ask for: {needless}. Nothing was run. Leave out"
            " only this and request everything else again."
            if needless
            else None
        )

    unreadable = len(requests) - len(valid)
    # What the unreadable ones were meant to choose is not known.
    missing = asked - chosen if is_first and not unreadable else Values()

    if sum(map(len, valid)) + unreadable > allowance:
        rest = f"Too many requests: {allowance} more can run. Nothing was run."
        missing = Values()
    elif any(errors):
        rest = (
            "This request is valid but was not run, because another one is not. Repeat"
            " it together with the corrected one."
        )
    elif missing:
        rest = "This request is valid but was not run."
    else:
        return valid

    addition = (
        f" What the question asks for and you did not request: {missing}."
        f"{_PARTS_NOTE if missing.time_in_range else ''}"
        " Request everything it asks for in one step."
        if missing
        else ""
    )
    raise RejectedRequestsError([(error or rest) + addition for error in errors])


def _validate(
    request: ToolRequest, periods: Sequence[RequestedPeriod], target_range: TargetRange
) -> tuple[list[ValidRequest], Values]:
    """Return the runs, one for each period, and the values they are chosen for."""
    try:
        if request.name == DATA_RANGE_TOOL.name:
            _Arguments.model_validate(request.arguments)
            return [DataRangeRequest()], Values(data_range=True)

        if request.name == STATISTICS_TOOL.name:
            values = _StatisticsArguments.model_validate(request.arguments).values
            chosen = Values(frozenset(values))
            in_order = tuple(value for value in Statistic if value in values)
            return [StatisticsRequest(period, in_order) for period in periods], chosen

        if request.name == TIME_IN_RANGE_TOOL.name:
            arguments = _TimeInRangeArguments.model_validate(request.arguments)
            parts = tuple(part for part in RangePart if part in arguments.parts)
            units = tuple(unit for unit in RangeUnit if unit in arguments.units)
            return [
                TimeInRangeRequest(period, target_range, parts, units)
                for period in periods
            ], Values.of_time_in_range(parts, units)
    except ValidationError:
        raise _RequestError(_explain_arguments(request.name)) from None

    names = ", ".join(tool.name for tool in TOOL_DEFINITIONS)
    raise _RequestError(f"Unknown tool. Available tools: {names}.")


def _explain_arguments(name: str) -> str:
    [parameters] = [tool.parameters for tool in TOOL_DEFINITIONS if tool.name == name]
    allowed = " and ".join(
        f"{argument}, a list of {', '.join(schema['items']['enum'])}"
        for argument, schema in parameters["properties"].items()
    )
    return (
        "Invalid arguments. This tool takes"
        f" {f'only {allowed}' if allowed else 'no arguments'}. Periods and limits are"
        " taken from the question and cannot be changed."
    )


def describe_arguments(
    request: StatisticsRequest | TimeInRangeRequest, timezone: ZoneInfo
) -> dict[str, Any]:
    """Give the period as the question named it, the choice of the model, the limits of
    the question and the computed bounds.

    For dates the bounds replace the first and the last day, so that start and end
    mean the same for every period.
    """
    choice: dict[str, Any]
    if isinstance(request, StatisticsRequest):
        choice = {"values": list(request.values)}
    else:
        choice = {
            "parts": list(request.parts),
            "units": list(request.units),
            **_describe_limits(request.target_range),
        }

    return {
        **request.requested.period.model_dump(exclude_none=True),
        **choice,
        **_describe_bounds(request.requested.interval, timezone),
    }


def describe_data_range(data_range: DataRange, timezone: ZoneInfo) -> dict[str, Any]:
    return {
        "first_measurement_at": _describe_moment(
            data_range.first_measurement_at, timezone
        ),
        "last_measurement_at": _describe_moment(
            data_range.last_measurement_at, timezone
        ),
        "measurement_count": data_range.measurement_count,
    }


def describe_statistics(
    current: PeriodStatistics,
    timezone: ZoneInfo,
    *,
    earlier: Sequence[PeriodStatistics] = (),
) -> dict[str, Any]:
    """Give the values with the period they are for, or without them if too few.

    The differences from the earlier periods come with them.
    """
    statistics = current.statistics
    period = _describe_period(current.interval, timezone)

    if (
        statistics.count < MIN_MEASUREMENTS
        or statistics.mean is None
        or statistics.minimum is None
        or statistics.maximum is None
    ):
        return {**period, **_describe_insufficient_data(statistics.count)}

    return {
        **period,
        "mean": _round(statistics.mean),
        "minimum": _round(statistics.minimum),
        "maximum": _round(statistics.maximum),
        "measurement_count": statistics.count,
        **_describe_comparisons(
            current.interval,
            (
                (other.interval, _compare_statistics(current, other))
                for other in earlier
            ),
            timezone,
        ),
    }


def describe_time_in_range(
    current: PeriodTimeInRange,
    timezone: ZoneInfo,
    *,
    earlier: Sequence[PeriodTimeInRange] = (),
) -> dict[str, Any]:
    """Give the shares and durations, or nothing of them if there is too little data.

    Only the shares are compared with earlier periods: durations depend on how long
    the periods are and how much of them is covered.
    """
    statistics = current.statistics
    period = _describe_period(current.interval, timezone)

    if (
        statistics is None
        or statistics.measurement_count < MIN_MEASUREMENTS
        or statistics.in_range_percentage is None
        or statistics.below_range_percentage is None
        or statistics.above_range_percentage is None
        or statistics.coverage_percentage is None
    ):
        count = statistics.measurement_count if statistics else 0
        return {**period, **_describe_insufficient_data(count)}

    return {
        **period,
        **_describe_limits(current.target_range),
        "in_range_percentage": _round(statistics.in_range_percentage),
        "below_range_percentage": _round(statistics.below_range_percentage),
        "above_range_percentage": _round(statistics.above_range_percentage),
        "in_range_duration": format_duration(statistics.in_range_duration),
        "below_range_duration": format_duration(statistics.below_range_duration),
        "above_range_duration": format_duration(statistics.above_range_duration),
        "coverage_percentage": _round(statistics.coverage_percentage),
        "covered_duration": format_duration(statistics.valid_duration),
        "measurement_count": statistics.measurement_count,
        "low_coverage": statistics.coverage_percentage < LOW_COVERAGE,
        **_describe_comparisons(
            current.interval,
            (
                (other.interval, _compare_time_in_range(current, other))
                for other in earlier
            ),
            timezone,
        ),
    }


def _compare_statistics(
    current: PeriodStatistics, other: PeriodStatistics
) -> dict[str, ComparedValues]:
    comparison = compare_statistics(current.statistics, other.statistics)
    # The difference would reveal values that were withheld.
    if comparison is None or other.statistics.count < MIN_MEASUREMENTS:
        return {}

    return {
        "mean": comparison.mean,
        "minimum": comparison.minimum,
        "maximum": comparison.maximum,
    }


def _compare_time_in_range(
    current: PeriodTimeInRange, other: PeriodTimeInRange
) -> dict[str, ComparedValues]:
    if (
        current.statistics is None
        or other.statistics is None
        or other.statistics.measurement_count < MIN_MEASUREMENTS
    ):
        return {}

    comparison = compare_time_in_range(current.statistics, other.statistics)
    if comparison is None:
        return {}

    return {
        "in_range_percentage": comparison.in_range_percentage,
        "below_range_percentage": comparison.below_range_percentage,
        "above_range_percentage": comparison.above_range_percentage,
    }


def _describe_comparisons(
    current: Interval | None,
    compared: Iterable[tuple[Interval | None, Mapping[str, ComparedValues]]],
    timezone: ZoneInfo,
) -> dict[str, Any]:
    """Give compared_with, or nothing if there is no other period with values."""
    comparisons: dict[Interval | None, dict[str, Any]] = {}
    period = _describe_interval(current, timezone)
    for interval, values_by_name in compared:
        # A period can be requested again.
        if not values_by_name or interval == current:
            continue

        other_period = _describe_interval(interval, timezone)
        comparisons[interval] = other_period | {
            name: _describe_compared(values, period, other_period)
            for name, values in values_by_name.items()
        }

    return {"compared_with": list(comparisons.values())} if comparisons else {}


def _describe_compared(
    values: ComparedValues,
    first_period: dict[str, str | None],
    second_period: dict[str, str | None],
) -> dict[str, Any]:
    """Name the period with the higher value, which no sign can be misread for."""
    difference = _round(values.difference)
    higher_in = first_period if values.first > values.second else second_period
    return {
        "difference": difference,
        # The values alone do not tell it: both can be the same after rounding.
        "higher_in": higher_in if difference else None,
    }


def _describe_period(interval: Interval | None, timezone: ZoneInfo) -> dict[str, Any]:
    """Give what the result of every tool with a period begins with."""
    return {**_describe_interval(interval, timezone), "timezone": timezone.key}


def _describe_insufficient_data(count: int) -> dict[str, Any]:
    return {"measurement_count": count, "insufficient_data": True}


def _describe_limits(target_range: TargetRange) -> dict[str, Any]:
    return {
        "lower_bound": float(target_range.lower_bound),
        "upper_bound": float(target_range.upper_bound),
    }


def _describe_interval(
    interval: Interval | None, timezone: ZoneInfo
) -> dict[str, str | None]:
    return {
        **_describe_bounds(interval, timezone),
        **_describe_days(interval, timezone),
    }


def _describe_bounds(
    interval: Interval | None, timezone: ZoneInfo
) -> dict[str, str | None]:
    return {
        "start": _describe_moment(interval.start if interval else None, timezone),
        "end": _describe_moment(interval.end if interval else None, timezone),
    }


def _describe_days(
    interval: Interval | None, timezone: ZoneInfo
) -> dict[str, str | None]:
    """Give the first and the last day of the period, both included."""
    if interval is None:
        return {"first_day": None, "last_day": None}

    # The period is empty at the very moment it begins.
    last_moment = max(interval.start, interval.end - timedelta.resolution)
    return {
        "first_day": _to_timezone(interval.start, timezone).date().isoformat(),
        "last_day": _to_timezone(last_moment, timezone).date().isoformat(),
    }


def format_duration(duration: timedelta) -> str:
    """Give whole minutes, half a minute rounded up, in hours and minutes."""
    minutes = (duration + timedelta(seconds=30)) // timedelta(minutes=1)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{hours} h"] if hours else []
    if minutes or not hours:
        parts.append(f"{minutes} min")

    return " ".join(parts)


def _round(value: Decimal) -> float:
    """Round to one decimal, as in the answer."""
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _describe_moment(moment: datetime | None, timezone: ZoneInfo) -> str | None:
    """Give the time in the User's time zone."""
    if moment is None:
        return None

    return _to_timezone(moment, timezone).isoformat()


def _to_timezone(moment: datetime, timezone: ZoneInfo) -> datetime:
    try:
        return moment.astimezone(timezone)
    except OverflowError:
        # Outside the years 1 to 9999 in this time zone.
        return moment.astimezone(UTC)
