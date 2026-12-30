"""An answer that breaks a rule is given back once and never returned."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.llm.provider import TextAnswer, ToolRequests, UserMessage
from tests.assistant import (
    ask,
    create_dataset,
    explain,
    measured,
    statistics,
    time_in_range,
)
from tests.llm import ScriptedProvider, UseProvider

QUESTION = "Compare my time in range in October 2025 and November 2025"
IN_PERCENTAGE = time_in_range(["in_range"], ["percentage"])
MEASUREMENTS = measured(
    *(
        (datetime(2025, month, 10, hour, tzinfo=UTC), value)
        for month, values in [
            (10, ["5.00", "6.00", "7.00", "12.00"]),
            (11, ["5.00", "8.00", "11.00", "12.00"]),
        ]
        for hour, value in enumerate(values)
    )
)
# In range for 75.0% and 50.0% of the time that has data.
GOOD = (
    "In October ({p1}) the time in the target range ({limits}) was"
    " {p1_in_range_percentage}. That is {p1_in_range_than_p2} than in November ({p2}):"
    " then it was {p2_in_range_percentage}. In October the data covers only"
    " {p1_coverage}. In November the data covers only {p2_coverage}."
)
BROKEN = [
    ("references", GOOD.replace("{p2_in_range_percentage}", "{p2_mean}")),
    (
        "references",
        GOOD.replace(" In November the data covers only {p2_coverage}.", ""),
    ),
    ("references", GOOD.replace("{limits}", "{ limits }")),
    (
        "numbers",
        GOOD.replace("{p1_in_range_percentage}", "{p1_in_range_percentage} 75"),
    ),
    ("names", GOOD.replace("data covers only {p2", "average is {p2")),
    ("periods", GOOD.replace("In October (", "In September (")),
    ("comparisons", f"Yes. {GOOD}"),
    ("shares", GOOD.replace("_percentage}. That", "_percentage} of the month. That")),
    ("names", GOOD.replace("{p2_coverage}.", "{p2_coverage}, below the range.")),
    ("claims", GOOD.replace("{p2_coverage}.", "{p2_coverage}, because of a holiday.")),
    ("claims", f"{GOOD} This is because of a holiday."),
    ("language", GOOD.replace("In October the", "В October the")),
]


@pytest.mark.anyio
async def test_values_are_put_in_place_of_the_references(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(IN_PERCENTAGE, TextAnswer(GOOD)))

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "In October (1–31 October 2025) the time in the target range (3.9–10.0 mmol/L)"
        " was 75.0%. That is 25.0 percentage points higher than in November (1–30"
        " November 2025): then it was 50.0%. In October the data covers only 0.1%. In"
        " November the data covers only 0.1%."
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
        ScriptedProvider(IN_PERCENTAGE, TextAnswer(answer), TextAnswer(GOOD))
    )

    response = await ask(client, dataset_id, question=QUESTION)

    assert response.status_code == 200
    assert "25.0 percentage points higher than in November" in response.json()["answer"]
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
        ScriptedProvider(IN_PERCENTAGE, *[TextAnswer(answer)] * 2, explain)
    )

    response = await ask(client, dataset_id, question=QUESTION)

    # No text, no part of it and no results.
    assert response.status_code == 502
    assert response.json() == {"detail": "Language model gave no usable answer"}
    assert len(provider.calls) == 3
    text = logged()
    assert re.search(rf"Answer rejected: rules=[\w,]*{rule}[\w,]* count=\d", text)
    assert "Question failed: stage=explanation error=ExplanationError" in text
    for private in ["October", "November", "} 75", "75.0", "{p1", "holiday"]:
        assert private not in text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "script",
    [
        # Tools can run again after the correction, but there is only one.
        [IN_PERCENTAGE, TextAnswer("Good."), IN_PERCENTAGE, TextAnswer("Good.")],
        # The fourth call is the last one, so nothing can be corrected.
        [*[IN_PERCENTAGE] * 3, TextAnswer("Good.")],
    ],
    ids=["with a tool in between", "in the last model call"],
)
async def test_only_one_correction_is_possible(
    client: AsyncClient,
    use_provider: UseProvider,
    script: list[TextAnswer | ToolRequests],
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(*script, explain))

    response = await ask(client, dataset_id, question="Time in range in October 2025")

    assert response.status_code == 502
    assert len(provider.calls) == len(script)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "answer",
    [
        # October has 7.5 and November 9.0. In the words of the model, and by the
        # periods of the difference.
        "In November ({p2}) the average was {p2_mean}, less than in October ({p1}):"
        " {p1_mean} and {p1_mean_than_p2} than in November.",
        "In November ({p2}) the average was {p2_mean}. That is {p1_mean_than_p2} than"
        " in October ({p1}), when the average was {p1_mean}.",
    ],
)
async def test_wrong_direction_is_never_returned(
    client: AsyncClient, use_provider: UseProvider, answer: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(statistics("mean"), *[TextAnswer(answer)] * 2))

    response = await ask(
        client,
        dataset_id,
        question="Is my average in October 2025 higher than in November 2025?",
    )

    assert response.status_code == 502


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("answer", "returned"),
    [
        (
            "In October ({p1}) the time above the target range ({limits}) was"
            " {p1_above_range_percentage}, which is {p1_above_range_than_p2} than in"
            " November ({p2}): then it was {p2_above_range_percentage}.",
            True,
        ),
        (
            "In October ({p1}) the time above the target range ({limits}) was"
            " {p1_above_range_percentage}, which is less than in November ({p2}): then"
            " it was {p2_above_range_percentage}, {p1_above_range_than_p2}.",
            False,
        ),
        (
            "In November ({p2}) the time above the target range ({limits}) was"
            " {p2_above_range_percentage}, which is {p1_above_range_than_p2} than in"
            " October ({p1}): then it was {p1_above_range_percentage}.",
            False,
        ),
    ],
    ids=["right", "in the words of the model", "periods swapped"],
)
async def test_the_higher_percentage_is_never_called_less(
    client: AsyncClient, use_provider: UseProvider, answer: str, returned: bool
):
    # Above for 13 of 85 and for 12 of 81 hours: 15.3% and 14.8%.
    measurements = measured(
        *(
            (start + timedelta(hours=hour), "12.00" if hour < above else "7.00")
            for start, above, hours in [
                (datetime(2025, 10, 6, tzinfo=UTC), 13, 85),
                (datetime(2025, 11, 3, tzinfo=UTC), 12, 81),
            ]
            for hour in range(hours)
        )
    )
    dataset_id = await create_dataset(client, measurements)
    coverage = (
        " In October the data covers only {p1_coverage}. In November the data covers"
        " only {p2_coverage}."
    )
    use_provider(
        ScriptedProvider(
            time_in_range(["above_range"], ["percentage"]),
            *[TextAnswer(answer + coverage)] * 2,
        )
    )

    response = await ask(
        client,
        dataset_id,
        question="Compare my time above the target range in October 2025 and"
        " November 2025",
    )

    assert response.status_code == (200 if returned else 502)
    if returned:
        assert (
            "was 15.3%, which is 0.5 percentage points higher than in November"
            in (response.json()["answer"])
        )
        assert "then it was 14.8%" in response.json()["answer"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "reason",
    [
        ", и это из-за стресса",
        ". Причина в стрессе",
        ". Это из-за стресса {p1_mean}",
    ],
)
async def test_invented_reason_is_rejected_in_russian(
    client: AsyncClient, use_provider: UseProvider, reason: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    good = "В октябре ({p1}) средний уровень глюкозы составил {p1_mean}"
    provider = use_provider(
        ScriptedProvider(
            statistics("mean"), TextAnswer(f"{good}{reason}."), TextAnswer(f"{good}.")
        )
    )

    response = await ask(
        client, dataset_id, question="Какой был средний сахар в октябре 2025 года?"
    )

    assert response.json()["answer"] == (
        "В октябре (1–31 октября 2025 года) средний уровень глюкозы составил 7,5"
        " ммоль/л."
    )
    assert len(provider.calls) == 3


@pytest.mark.anyio
async def test_formatting_of_the_model_is_not_returned(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    answer = "In **October** ({p1}) the average was `{p1_mean}`.\n"
    use_provider(ScriptedProvider(statistics("mean"), TextAnswer(answer)))

    response = await ask(client, dataset_id, question="My average in October 2025")

    assert response.json()["answer"] == (
        "In October (1–31 October 2025) the average was 7.5 mmol/L."
    )
