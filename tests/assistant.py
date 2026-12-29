"""Questions to the assistant and the data they are about, for tests."""

import json
from datetime import datetime
from typing import Any

from httpx import AsyncClient, Response

from app.llm.provider import Message, ToolRequest, ToolRequests, ToolResultMessage

DATASETS = "/api/v1/datasets"
DATA_RANGE = ToolRequests((ToolRequest("get_dataset_data_range", {}),))


def statistics(*values: str) -> ToolRequests:
    return ToolRequests((ToolRequest("get_statistics", {"values": list(values)}),))


def time_in_range(parts: list[str], units: list[str]) -> ToolRequests:
    arguments = {"parts": parts, "units": units}
    return ToolRequests((ToolRequest("get_time_in_range", arguments),))


def together(*requests: ToolRequests) -> ToolRequests:
    return ToolRequests(tuple(r for each in requests for r in each.requests))


async def create_dataset(
    client: AsyncClient,
    measurements: list[dict[str, str]] | None = None,
    name: str = "Mine",
) -> str:
    created = await client.post(DATASETS, json={"name": name})
    dataset_id = created.json()["id"]
    if measurements:
        stored = await client.post(
            f"{DATASETS}/{dataset_id}/measurements/bulk",
            json={"measurements": measurements},
        )
        assert stored.status_code == 201
    return dataset_id


async def ask(client: AsyncClient, dataset_id: str, **body: Any) -> Response:
    # Escaped by json.dumps, so that an unpaired surrogate can be sent.
    return await client.post(
        f"{DATASETS}/{dataset_id}/ask",
        content=json.dumps({"question": "What period does my data cover?"} | body),
        headers={"Content-Type": "application/json"},
    )


def without_bounds(result: dict[str, Any]) -> dict[str, Any]:
    """What the model sees of the result that the client gets."""
    return {k: v for k, v in result.items() if k not in {"start", "end"}}


def measured(*measurements: tuple[datetime, str]) -> list[dict[str, str]]:
    return [
        {"measured_at": measured_at.isoformat(), "value": value}
        for measured_at, value in measurements
    ]


def errors_given(messages: list[Message]) -> list[str]:
    """The errors at the end of the exchange, one per rejected request."""
    requests = [type(message) for message in messages].index(ToolRequests)
    results = messages[requests + 1 :]
    assert all(isinstance(result, ToolResultMessage) for result in results)
    contents = [
        json.loads(result.content)
        for result in results
        if isinstance(result, ToolResultMessage)
    ]
    assert all(content.keys() == {"error"} for content in contents)
    return [content["error"] for content in contents]
