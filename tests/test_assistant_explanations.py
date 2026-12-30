"""An answer that breaks a rule is given back once and never returned."""

import re
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.llm.provider import TextAnswer, ToolRequests, UserMessage
from tests.assistant import analyze, ask, create_dataset, explain, measured, quoting
from tests.llm import ScriptedProvider, UseProvider

QUESTION = "What was my average in October 2025?"
IN_OCTOBER = analyze("month", month=10, year=2025)
MEASUREMENTS = measured(
    *(
        (datetime(2025, 10, 10, hour, tzinfo=UTC), value)
        for hour, value in enumerate(["5.00", "6.00", "7.00", "12.00"])
    )
)
GOOD = (
    "In October ({period}) your average glucose was {average}. The data covers only"
    " {coverage}."
)
BROKEN = [
    ("references", GOOD.replace("{coverage}", "{maximum}")),
    ("references", GOOD.replace(" The data covers only {coverage}.", "")),
    ("references", GOOD.replace("{average}", "{ average }")),
    ("numbers", GOOD.replace("{average}", "{average} 75")),
    ("names", GOOD.replace("average glucose", "maximum glucose")),
    ("periods", GOOD.replace("In October (", "In September (")),
    ("comparisons", GOOD.replace("{average}.", "{average}, higher than usual.")),
    ("claims", GOOD.replace("{coverage}.", "{coverage}, because of a holiday.")),
    ("claims", f"{GOOD} This is because of a holiday."),
    ("language", GOOD.replace("In October", "В October")),
]


@pytest.mark.anyio
async def test_values_are_put_in_place_of_the_references(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(IN_OCTOBER, TextAnswer(GOOD)))

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "In October (1–31 October 2025) your average glucose was 7.5 mmol/L. The data"
        " covers only 0.1%."
    )
    assert len(provider.calls) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "answer", [answer for _, answer in BROKEN], ids=[rule for rule, _ in BROKEN]
)
async def test_answer_that_breaks_a_rule_is_written_again(
    client: AsyncClient, use_provider: UseProvider, answer: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(IN_OCTOBER, TextAnswer(answer), TextAnswer(GOOD))
    )

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 200
    assert "average glucose was 7.5 mmol/L" in response.json()["answer"]
    rejected, correction = provider.calls[2][0][-2:]
    assert rejected == TextAnswer(answer)
    assert isinstance(correction, UserMessage)
    assert "cannot be used:\n- " in correction.content


@pytest.mark.anyio
@pytest.mark.parametrize(("rule", "answer"), BROKEN, ids=[rule for rule, _ in BROKEN])
async def test_answer_that_breaks_a_rule_twice_is_never_returned(
    client: AsyncClient,
    use_provider: UseProvider,
    logged: Callable[[], str],
    rule: str,
    answer: str,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(IN_OCTOBER, *[TextAnswer(answer)] * 2, explain)
    )

    response = await ask(client, dataset_id, question=QUESTION)

    # No text, no part of it and no results.
    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == 3
    text = logged()
    assert re.search(rf"Answer rejected: rules=[\w,]*{rule}[\w,]* count=\d", text)
    assert "Question failed: stage=explanation error=ExplanationError" in text
    for private in ["October", "September", "} 75", "7.5", "{average", "holiday"]:
        assert private not in text


@pytest.mark.anyio
@pytest.mark.parametrize("tool_first", [True, False])
async def test_only_one_correction_is_possible(
    client: AsyncClient, use_provider: UseProvider, tool_first: bool
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    unusable: list[TextAnswer | ToolRequests] = [IN_OCTOBER, TextAnswer("Good.")]
    if not tool_first:
        unusable.reverse()
    provider = use_provider(ScriptedProvider(IN_OCTOBER, *unusable, explain))

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 502
    assert len(provider.calls) == 3


@pytest.mark.anyio
async def test_a_tool_requested_again_does_not_run_again(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(IN_OCTOBER, analyze("yesterday"), explain))

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 200
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["arguments"]["period"]["kind"] == "month"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reason",
    [
        ", и это из-за стресса",
        ". Причина в стрессе",
        ". Это из-за стресса {average}",
    ],
)
async def test_invented_reason_is_rejected_in_russian(
    client: AsyncClient, use_provider: UseProvider, reason: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    question = "Какой был средний сахар в октябре 2025 года?"
    good = "В октябре ({period}) средний уровень глюкозы составил {average}"
    coverage = " Данные охватывают только {coverage}."
    provider = use_provider(
        ScriptedProvider(
            quoting(question, IN_OCTOBER),
            TextAnswer(f"{good}{reason}.{coverage}"),
            TextAnswer(f"{good}.{coverage}"),
        )
    )

    response = await ask(client, dataset_id, question=question)

    assert response.json()["answer"] == (
        "В октябре (1–31 октября 2025 года) средний уровень глюкозы составил 7,5"
        " ммоль/л. Данные охватывают только 0,1%."
    )
    assert len(provider.calls) == 3


@pytest.mark.anyio
async def test_formatting_of_the_model_is_not_returned(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    answer = (
        "In **October** ({period}) the average was `{average}`. The data covers only"
        " {coverage}.\n"
    )
    use_provider(ScriptedProvider(IN_OCTOBER, TextAnswer(answer)))

    response = await ask(client, dataset_id, question="My average in October 2025")

    assert response.json()["answer"] == (
        "In October (1–31 October 2025) the average was 7.5 mmol/L. The data covers"
        " only 0.1%."
    )
