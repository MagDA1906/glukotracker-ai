"""The tools the model may request and the form in which it sees their results."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter, ValidationError

from app.llm.provider import ToolDefinition, ToolRequest
from app.services.analytics.data_range import DataRange
from app.services.analytics.statistics import GlucoseStatistics
from app.services.assistant.periods import (
    PERIOD_EXAMPLES,
    PERIOD_PARAMETERS,
    Interval,
    Period,
    PeriodError,
    compute_interval,
)

# Fewer would reveal single values. It lowers that risk but does not remove it.
MIN_MEASUREMENTS = 4

DATA_RANGE_TOOL = ToolDefinition(
    name="get_dataset_data_range",
    description=(
        "Get the times of the first and the last glucose measurement"
        " and the number of measurements. It takes no arguments."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
)

STATISTICS_TOOL = ToolDefinition(
    name="get_statistics",
    description=(
        "Get the mean, minimum and maximum glucose in mmol/L and the number of"
        " measurements in one period. Call it once for each period."
        " first_day and last_day in the result are the days of the period, both"
        " included."
        " Never call it if the question is about nights, mornings, other parts of"
        " the day, days of the week or the time of some activity: it cannot filter by"
        " them, and values for the whole period would be misleading. Call"
        " report_unsupported_filter instead."
        f" Examples of arguments: {PERIOD_EXAMPLES}."
    ),
    parameters=PERIOD_PARAMETERS,
)

# It never runs: requesting it ends the work with tools. The real model tends to
# request some tool even after it has decided to decline, so it needs one for that.
# Nothing reads the argument: the call alone is enough.
UNSUPPORTED_FILTER_TOOL = ToolDefinition(
    name="report_unsupported_filter",
    description=(
        "Call this, and no other tool, if the question is only about a part of the"
        " day (night, morning, after meals, from 8 to 10), some days of the week"
        " (weekends, Mondays) or the time of some activity or state (during sport,"
        " while ill)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "filter": {
                "type": "string",
                "enum": ["part_of_day", "days_of_week", "activity"],
            }
        },
        "required": ["filter"],
        "additionalProperties": False,
    },
)

TOOL_DEFINITIONS = (UNSUPPORTED_FILTER_TOOL, DATA_RANGE_TOOL, STATISTICS_TOOL)


_PERIOD_ADAPTER: TypeAdapter[Period] = TypeAdapter(Period)


@dataclass(frozen=True)
class DataRangeRequest:
    """A valid request for the Data Range."""


@dataclass(frozen=True)
class StatisticsRequest:
    """A valid request for statistics, with the bounds of its period."""

    period: Period
    # None if there is no data that the period could cover.
    interval: Interval | None


ValidRequest = DataRangeRequest | StatisticsRequest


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
    now: datetime,
    timezone: ZoneInfo,
    data_range: DataRange,
) -> list[ValidRequest]:
    """Return the requests ready to run, or raise RejectedRequestsError."""
    valid: list[ValidRequest] = []
    errors: list[str | None] = []
    for request in requests:
        try:
            valid.append(
                _validate(request, now=now, timezone=timezone, data_range=data_range)
            )
            errors.append(None)
        except _RequestError as error:
            errors.append(str(error))

    if len(requests) > allowance:
        rest = f"Too many requests: {allowance} more can run. Nothing was run."
    elif any(errors):
        rest = "This request is valid but was not run, because another one is not."
    else:
        return valid

    raise RejectedRequestsError([error or rest for error in errors])


def _validate(
    request: ToolRequest, *, now: datetime, timezone: ZoneInfo, data_range: DataRange
) -> ValidRequest:
    if request.name == DATA_RANGE_TOOL.name:
        if request.arguments:
            raise _RequestError("Invalid arguments. This tool takes no arguments.")

        return DataRangeRequest()

    if request.name == STATISTICS_TOOL.name:
        try:
            period = _PERIOD_ADAPTER.validate_python(request.arguments)
            interval = compute_interval(
                period, now=now, timezone=timezone, data_range=data_range
            )
        except ValidationError:
            raise _RequestError(
                "Invalid arguments. period is only a name, and the other values"
                f" are separate arguments. Examples of valid ones: {PERIOD_EXAMPLES}."
                " n is a positive integer. start and end are MM-DD."
            ) from None
        except PeriodError as error:
            raise _RequestError(
                f"Invalid arguments. {error} If the question asks for exactly this,"
                " explain it and do not use another period."
            ) from None

        return StatisticsRequest(period, interval)

    names = ", ".join(tool.name for tool in TOOL_DEFINITIONS)
    raise _RequestError(f"Unknown tool. Available tools: {names}.")


def describe_period(
    period: Period, interval: Interval | None, timezone: ZoneInfo
) -> dict[str, Any]:
    """Give the period as it was requested, and the bounds computed for it.

    For dates the bounds replace the first and the last day, so that start and end
    mean the same for every period.
    """
    return {
        **period.model_dump(exclude_none=True),
        **_describe_bounds(interval, timezone),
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
    statistics: GlucoseStatistics, interval: Interval | None, timezone: ZoneInfo
) -> dict[str, Any]:
    """Give the values with the period they are for, or without them if too few."""
    period = {
        **_describe_bounds(interval, timezone),
        **_describe_days(interval, timezone),
        "timezone": timezone.key,
    }

    if (
        statistics.count < MIN_MEASUREMENTS
        or statistics.mean is None
        or statistics.minimum is None
        or statistics.maximum is None
    ):
        return {
            **period,
            "measurement_count": statistics.count,
            "insufficient_data": True,
        }

    return {
        **period,
        "mean": _round(statistics.mean),
        "minimum": _round(statistics.minimum),
        "maximum": _round(statistics.maximum),
        "measurement_count": statistics.count,
    }


def describe_for_model(result: dict[str, Any]) -> dict[str, Any]:
    """Leave out the bounds of a period, which first_day and last_day replace.

    The model took the day of end, which is not included, for the last one, even
    when it was told not to.
    """
    return {
        name: value for name, value in result.items() if name not in ("start", "end")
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


def _round(value: Decimal) -> float:
    """Round to one decimal, so that the model does not have to."""
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _describe_moment(moment: datetime | None, timezone: ZoneInfo) -> str | None:
    """Give the time in the User's time zone, so that the model converts nothing."""
    if moment is None:
        return None

    return _to_timezone(moment, timezone).isoformat()


def _to_timezone(moment: datetime, timezone: ZoneInfo) -> datetime:
    try:
        return moment.astimezone(timezone)
    except OverflowError:
        # Outside the years 1 to 9999 in this time zone.
        return moment.astimezone(UTC)
