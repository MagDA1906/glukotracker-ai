"""Questions to the assistant and the data they are about, for tests."""

import json
from collections.abc import Sequence
from datetime import datetime, tzinfo
from typing import Any, Self

from httpx import AsyncClient, Response

from app.llm.provider import (
    Message,
    SystemMessage,
    TextAnswer,
    ToolRequest,
    ToolRequests,
    ToolResultMessage,
)

DATASETS = "/api/v1/datasets"
DATA_RANGE = ToolRequests((ToolRequest("get_dataset_data_range", {}),))


def statistics(*values: str) -> ToolRequests:
    return ToolRequests((ToolRequest("get_statistics", {"values": list(values)}),))


def time_in_range(parts: list[str], units: list[str]) -> ToolRequests:
    arguments = {"parts": parts, "units": units}
    return ToolRequests((ToolRequest("get_time_in_range", arguments),))


def together(*requests: ToolRequests) -> ToolRequests:
    return ToolRequests(tuple(r for each in requests for r in each.requests))


def fixed_datetime(moment: str) -> type[datetime]:
    """A datetime whose now is always this moment, given in ISO format."""

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromisoformat(moment).astimezone(tz)

    return FixedDatetime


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


# What each value is called, in English and in Russian.
_CALLED = {
    "mean": ("the average was", "средний уровень составил"),
    "minimum": ("the minimum was", "минимум составил"),
    "maximum": ("the maximum was", "максимум составил"),
    "measurement_count": ("there were", "было"),
    "in_range": ("the time in range was", "время в диапазоне составило"),
    "below_range": ("the time below the range was", "время ниже диапазона составило"),
    "above_range": ("the time above the range was", "время выше диапазона составило"),
    "coverage": ("the data covers only", "данные охватывают только"),
    "too_few": ("there are", "есть"),
}


def facts_given(messages: Sequence[Message]) -> dict[str, str]:
    """The references that the model was given, with their meanings."""
    return {
        fact["reference"][1:-1]: fact["meaning"]
        for message in messages
        if isinstance(message, ToolResultMessage)
        for fact in json.loads(message.content).get("facts", [])
    }


def explain(messages: Sequence[Message]) -> TextAnswer:
    """Write a right answer from the facts that the model was given."""
    assert isinstance(messages[0], SystemMessage)
    russian = messages[0].content.endswith("Russian")
    facts = facts_given(messages)
    return TextAnswer(" ".join(_explain(name, facts, russian) for name in facts))


def _explain(name: str, facts: dict[str, str], russian: bool) -> str:
    if name == "limits":
        return f"{'Целевой диапазон' if russian else 'The target range'}: {{limits}}."
    if name in ("data_range", "no_data"):
        return f"{'Ваши данные' if russian else 'Your data'}: {{{name}}}."

    for_period = "за" if russian else "for"
    number, _, value = name.partition("_")
    if not value:
        return f"{'Период' if russian else 'The period'}: {{{name}}}."

    [called] = [words for start, words in _CALLED.items() if value.startswith(start)]
    period = f"{for_period} {{{number}}}" if number in facts else "all data"
    compared = ""
    if value.endswith("_p2"):
        same = "same_as" in value
        than = ("сколько" if same else "чем") if russian else "as" if same else "than"
        compared = f" {than} {for_period} {{p2}}"
    return f"{period}: {called[russian]} {{{name}}}{compared}.".capitalize()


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
