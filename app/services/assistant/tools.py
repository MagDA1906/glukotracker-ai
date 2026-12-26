"""The tools the model may request and the form in which it sees their results."""

from datetime import datetime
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


def is_valid(request: ToolRequest) -> bool:
    """Whether the request names an existing tool and only arguments it takes."""
    return request.name == DATA_RANGE_TOOL.name and not request.arguments


def describe_data_range(data_range: DataRange, timezone: ZoneInfo) -> dict[str, Any]:
    """Give the times in the User's time zone, so that the model converts nothing."""

    def describe(moment: datetime | None) -> str | None:
        return moment.astimezone(timezone).isoformat() if moment else None

    return {
        "first_measurement_at": describe(data_range.first_measurement_at),
        "last_measurement_at": describe(data_range.last_measurement_at),
        "measurement_count": data_range.measurement_count,
    }
