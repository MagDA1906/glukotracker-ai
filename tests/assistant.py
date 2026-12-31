"""Questions to the assistant and the data they are about, for tests."""

import json
import re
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


# The words for the average in the questions of the tests.
_AVERAGE = re.compile(r"\b(?:average|mean|в среднем|средн\w+)\b", re.IGNORECASE)


def analyze(kind: str = "all_data", **period: Any) -> ToolRequests:
    """Choose the average, for a question that says "average"."""
    arguments = {
        "metric": "average",
        "metric_words": "average",
        "period": {"kind": kind, **period},
    }
    return ToolRequests((ToolRequest("analyze_period", arguments),))


def count(words: str, kind: str = "all_data", **period: Any) -> ToolRequests:
    """Choose the number of measurements, with the words that ask for it."""
    arguments = {
        "metric": "measurement_count",
        "metric_words": words,
        "period": {"kind": kind, **period},
    }
    return ToolRequests((ToolRequest("analyze_period", arguments),))


def quoting(question: str, requests: ToolRequests) -> ToolRequests:
    """Quote the word of this question instead, as the real model does."""
    words = _AVERAGE.search(question)
    assert words is not None
    return ToolRequests(
        tuple(
            ToolRequest(r.name, r.arguments | {"metric_words": words[0]})
            for r in requests.requests
        )
    )


def decline(reason: str = "other_calculation") -> ToolRequests:
    return ToolRequests((ToolRequest("decline", {"reason": reason}),))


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
        content=json.dumps({"question": "What is my average?"} | body),
        headers={"Content-Type": "application/json"},
    )


# In English and in Russian.
_SENTENCES = {
    "period": ("The period: {period}.", "Период: {period}."),
    "average": ("The average was {average}.", "Средний уровень составил {average}."),
    "coverage": (
        "The data covers only {coverage}.",
        "Данные охватывают только {coverage}.",
    ),
    "measurement_count": (
        "You have {measurement_count}.",
        "У вас {measurement_count}.",
    ),
    "too_few": (
        "There are only {too_few}, not enough to calculate it.",
        "Есть только {too_few}, этого слишком мало для расчёта.",
    ),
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
    return TextAnswer(
        " ".join(_SENTENCES[name][russian] for name in facts_given(messages))
    )


def measured(*measurements: tuple[datetime, str]) -> list[dict[str, str]]:
    return [
        {"measured_at": measured_at.isoformat(), "value": value}
        for measured_at, value in measurements
    ]


def error_given(messages: Sequence[Message]) -> str:
    """What the model was told about the requests that it made last."""
    *_, requests, result = messages
    assert isinstance(requests, ToolRequests)
    assert isinstance(result, ToolResultMessage)
    content = json.loads(result.content)
    assert content.keys() == {"error"}
    return content["error"]
