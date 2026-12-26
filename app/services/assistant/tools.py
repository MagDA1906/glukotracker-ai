"""The tools the model may request and the form in which it sees their results."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.llm.provider import ToolDefinition, ToolRequest
from app.services.analytics.data_range import DataRange

DATA_RANGE_TOOL = ToolDefinition(
    name="get_dataset_data_range",
    description=(
        "Get the times of the first and the last glucose measurement"
        " and the number of measurements. It takes no arguments."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
)

TOOL_DEFINITIONS = (DATA_RANGE_TOOL,)


def _find_error(request: ToolRequest) -> str | None:
    """Explain to the model what is wrong with its request, if anything is."""
    if request.name != DATA_RANGE_TOOL.name:
        names = ", ".join(tool.name for tool in TOOL_DEFINITIONS)
        return f"Unknown tool. Available tools: {names}."

    if request.arguments:
        return "Invalid arguments. This tool takes no arguments."

    return None


def find_errors(requests: Sequence[ToolRequest], *, allowance: int) -> list[str] | None:
    """Return an error for every request if they must not run."""
    errors = [_find_error(request) for request in requests]
    if len(requests) > allowance:
        rest = f"Too many requests: {allowance} more can run. Nothing was run."
    elif any(errors):
        rest = "This request is valid but was not run, because another one is not."
    else:
        return None

    return [error or rest for error in errors]


def describe_data_range(data_range: DataRange, timezone: ZoneInfo) -> dict[str, Any]:
    """Give the times in the User's time zone, so that the model converts nothing."""

    def describe(moment: datetime | None) -> str | None:
        if moment is None:
            return None

        try:
            return moment.astimezone(timezone).isoformat()
        except OverflowError:
            # Outside the years 1 to 9999 in this time zone.
            return moment.astimezone(UTC).isoformat()

    return {
        "first_measurement_at": describe(data_range.first_measurement_at),
        "last_measurement_at": describe(data_range.last_measurement_at),
        "measurement_count": data_range.measurement_count,
    }
