"""A question about how many measurements there are in one period."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient, Response

from app.llm.provider import TextAnswer, ToolRequest, ToolRequests
from tests.assistant import (
    analyze,
    ask,
    count,
    create_dataset,
    explain,
    facts_given,
    measured,
)
from tests.llm import ScriptedProvider, UseNow, UseProvider

# A Thursday, 14:20 in Berlin.
NOW = "2026-12-17T13:20:00+00:00"
# One in October, two in November, and three on the day of now.
MEASUREMENTS = measured(
    (datetime(2026, 10, 31, 22, 59, tzinfo=UTC), "5.00"),
    (datetime(2026, 10, 31, 23, 0, tzinfo=UTC), "6.00"),
    (datetime(2026, 11, 30, 22, 59, tzinfo=UTC), "7.00"),
    *((datetime(2026, 12, 17, hour, tzinfo=UTC), "8.00") for hour in (6, 7, 8)),
)


def assert_no_values(response: Response) -> None:
    assert response.status_code == 200
    assert response.json()["tool_calls"] == []
    assert not re.search(r"\d", response.json()["answer"])


@pytest.mark.anyio
async def test_the_number_comes_with_its_period_and_nothing_about_an_average(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(NOW)
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(
        ScriptedProvider(
            count("How many times", "month", month=11),
            TextAnswer("In November ({period}) you have {measurement_count}."),
        )
    )

    response = await ask(
        client,
        dataset_id,
        question="How many times did I test in November?",
        timezone="Europe/Berlin",
    )

    assert response.status_code == 200
    bounds = {
        "start": "2026-11-01T00:00:00+01:00",
        "end": "2026-12-01T00:00:00+01:00",
    }
    assert response.json() == {
        "answer": "In November (1–30 November 2026) you have 2 measurements.",
        "tool_calls": [
            {
                "name": "analyze_period",
                "arguments": {
                    "metric": "measurement_count",
                    "period": {"kind": "month", "month": 11},
                    **bounds,
                },
                "result": {
                    **bounds,
                    "first_day": "2026-11-01",
                    "last_day": "2026-11-30",
                    "timezone": "Europe/Berlin",
                    "measurement_count": 2,
                },
            }
        ],
    }
    assert facts_given(provider.calls[1][0]).keys() == {"period", "measurement_count"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "chosen", "answer"),
    [
        (
            "Сколько измерений вчера?",
            count("Сколько измерений", "yesterday"),
            "Период: 16 декабря 2026 года. У вас 0 измерений.",
        ),
        (
            "Сколько раз я мерил сахар в октябре?",
            count("Сколько раз я мерил", "month", month=10),
            "Период: 1–31 октября 2026 года. У вас 1 измерение.",
        ),
        (
            "Количество замеров за сегодня",
            count("Количество замеров", "today"),
            "Период: 17 декабря 2026 года, период ещё не закончился. У вас 3"
            " измерения.",
        ),
        (
            "How many readings do I have for yesterday?",
            count("How many readings", "yesterday"),
            "The period: 16 December 2026. You have 0 measurements.",
        ),
        (
            "Number of measurements in October",
            count("Number of measurements", "month", month=10),
            "The period: 1–31 October 2026. You have 1 measurement.",
        ),
        (
            "How many readings do I have?",
            count("How many readings"),
            "The period: 31 October – 17 December 2026. You have 6 measurements.",
        ),
    ],
)
async def test_no_number_is_too_small_to_be_told(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    chosen: ToolRequests,
    answer: str,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(chosen, explain))

    response = await ask(
        client, dataset_id, question=question, timezone="Europe/Berlin"
    )

    assert response.json()["answer"] == answer
    [tool_call] = response.json()["tool_calls"]
    assert "insufficient_data" not in tool_call["result"]


@pytest.mark.anyio
async def test_an_empty_dataset_has_no_measurements_and_no_dates(
    client: AsyncClient, use_provider: UseProvider
):
    dataset_id = await create_dataset(client)
    provider = use_provider(ScriptedProvider(count("Сколько измерений"), explain))

    response = await ask(client, dataset_id, question="Сколько измерений?")

    assert response.json()["answer"] == "У вас 0 измерений."
    [tool_call] = response.json()["tool_calls"]
    assert tool_call["result"] == {
        **dict.fromkeys(("start", "end", "first_day", "last_day")),
        "timezone": "UTC",
        "measurement_count": 0,
    }
    assert facts_given(provider.calls[1][0]).keys() == {"measurement_count"}


@pytest.mark.anyio
async def test_a_low_coverage_does_not_matter_for_the_number(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow
):
    use_now(NOW)
    start = datetime.fromisoformat(NOW) - timedelta(days=2)
    rows = [(start + number * timedelta(hours=1), "6.00") for number in range(24)]
    dataset_id = await create_dataset(client, measured(*rows))
    provider = use_provider(
        ScriptedProvider(count("How many tests", "past_days", n=2), explain)
    )

    response = await ask(
        client, dataset_id, question="How many tests in the last 2 days?"
    )

    assert "You have 24 measurements." in response.json()["answer"]
    assert "coverage" not in facts_given(provider.calls[1][0])


# --- Only some of the measurements, or how often ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    "question",
    [
        # A part of them.
        "Сколько измерений было выше нормы в ноябре?",
        "Сколько измерений ниже целевого диапазона?",
        "Сколько высоких измерений за неделю?",
        "Сколько раз сахар был низким вчера?",
        "Сколько повышенных показаний за месяц?",
        "Сколько измерений в норме?",
        "Сколько нормальных измерений в ноябре?",
        "Сколько гипогликемий было за месяц?",
        "Сколько раз были гипо?",
        "Сколько раз сахар падал за неделю?",
        "Сколько раз сахар подскакивал вчера?",
        "Сколько скачков было за неделю?",
        "Сколько плохих измерений в ноябре?",
        "Сколько измерений я пропустил на прошлой неделе?",
        "How many readings were above target in November?",
        "How many low readings did I have last week?",
        "How many readings were in range yesterday?",
        "How many hypos did I have in the last month?",
        "How many times was I high last week?",
        "How many spikes did I have yesterday?",
        "How many times did I drop in November?",
        "How many normal readings are there?",
        "How many measurements did I miss last week?",
        "How many consecutive readings did I have in November?",
        "How many different values are there?",
        "Сколько разных значений сахара было в ноябре?",
        "Сколько измерений подряд в ноябре?",
        "How many abnormal readings are there?",
        "How many readings were over ten last week?",
        "How many times did I exceed the threshold?",
        "How many readings were too large?",
        "How many readings were in the red?",
        "How many times did my sugar go up yesterday?",
        "What percentage of readings do I have in November?",
        "How many readings are lacking?",
        "Сколько завышенных измерений за неделю?",
        "Сколько аномальных измерений?",
        "Сколько измерений свыше десяти?",
        "Сколько измерений в красной зоне?",
        "Сколько раз сахар рос вчера?",
        "Сколько раз зашкаливало за неделю?",
        "Сколько измерений не хватает в ноябре?",
        "Какая доля измерений в ноябре?",
        # How often, and the number for something else than the whole period.
        "Как часто я меряю сахар?",
        "С какой частотой я мерил сахар в ноябре?",
        "Сколько измерений я обычно делаю?",
        "Среднее число измерений за неделю",
        "Сколько измерений в среднем за ноябрь?",
        "Сколько измерений я делаю за день?",
        "Сколько раз за день я меряю сахар?",
        "Насколько регулярно я мерил сахар в ноябре?",
        "С какой периодичностью я меряю сахар?",
        "How often do I test?",
        "How regularly do I test?",
        "At what interval do I test?",
        "How many readings do I take over a day?",
        "How frequently did I test in November?",
        "How many readings do I usually have?",
        "Average number of measurements last week",
        # Another value too, or a comparison.
        "Сколько измерений и какой минимум за неделю?",
        "Сколько измерений и какой максимум за неделю?",
        "Больше ли измерений в ноябре?",
        "Сколько измерений за неделю и какой был сахар?",
        "Сколько измерений за месяц, это мало?",
        "How many readings do I have and what is my HbA1c?",
        "Is the number of readings sufficient?",
        "How many readings do I have and what was my lowest last week?",
        "Did I test more in November?",
        # What there should be.
        "Сколько измерений нужно делать?",
        "How many measurements should I take?",
        "How many measurements do I need?",
        "Сколько мне надо измерений?",
        "How many good readings do I have?",
        "Сколько хороших измерений?",
    ],
)
async def test_a_part_or_a_rate_that_the_model_did_not_notice_is_declined(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow, question: str
):
    use_now(NOW)
    dataset_id = await create_dataset(client, MEASUREMENTS)
    # It quotes all of it, so nothing is wrong with the quote.
    provider = use_provider(ScriptedProvider(count(question), explain))

    response = await ask(client, dataset_id, question=question)

    assert_no_values(response)
    answer = response.json()["answer"]
    assert re.search("пока недоступен|not available yet", answer)
    # What can be asked instead.
    assert re.search("число всех измерений|number of all measurements", answer)
    assert len(provider.calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    "question",
    [
        "Сколько раз в день я меряю сахар?",
        "Сколько измерений ежедневно?",
        "Сколько дней я измерял сахар в ноябре?",
        "Сколько часов данных у меня за ноябрь?",
        "Сколько измерений было выше 10?",
        "How many tests a day do I do?",
        "How many readings per week?",
        "How many days did I test in November?",
        "How many readings were above 10 last week?",
    ],
)
async def test_numbers_per_time_and_of_days_never_reach_the_model(
    client: AsyncClient, use_provider: UseProvider, use_now: UseNow, question: str
):
    use_now(NOW)
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(count(question), explain))

    response = await ask(client, dataset_id, question=question)

    assert response.json()["tool_calls"] == []
    assert provider.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "question",
    [
        "Сколько всего измерений?",
        "Сколько замеров сахара я сделал?",
        "Сколько у меня записей о глюкозе в базе?",
        "Подскажи, пожалуйста, сколько раз я проверял сахар",
        "Можно узнать количество измерений?",
        "Какое общее число показаний глюкометра?",
        "How many times have I checked my sugar?",
        "Total number of readings, please",
        "How many blood glucose measurements are stored in my dataset?",
        "Could you count my readings?",
        # Parts have some of these words too.
        "Good morning! How many readings do I have?",
        "I need the number of my readings over all time",
        "Мне нужно количество измерений",
        "Хорошо, а сколько у меня измерений?",
        "Good night! How many readings do I have?",
        "I mean, how many readings do I have?",
        "How many readings under my account?",
        "Сколько измерений я сделал за всё время?",
    ],
)
async def test_common_words_do_not_prevent_the_number(
    client: AsyncClient, use_provider: UseProvider, question: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(count(question), explain))

    response = await ask(client, dataset_id, question=question)

    assert re.search("6 (?:измерений|measurements)", response.json()["answer"])


# --- The model has to show what asks for the number ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "first", "second"),
    [
        ("How many readings do I have?", "", "How many readings"),
        # The real model left out what is counted.
        ("Сколько у меня показаний?", "сколько", "сколько показаний"),
    ],
)
async def test_a_number_without_a_quote_can_be_requested_again(
    client: AsyncClient,
    use_provider: UseProvider,
    question: str,
    first: str,
    second: str,
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    provider = use_provider(ScriptedProvider(count(first), count(second), explain))

    response = await ask(client, dataset_id, question=question)

    assert re.search("6 (?:измерений|measurements)", response.json()["answer"])
    assert "metric_words do not show" in str(provider.calls[1][0][-1])


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("Сколько у меня данных?", "Сколько данных"),
        ("Сколько данных о глюкозе у меня есть?", "сколько данных"),
        ("Сколько у меня данных?", "Сколько у меня данных"),
        ("Сколько у меня есть значений?", "Сколько у меня есть значений"),
        ("Сколько значений в базе?", "Сколько значений"),
        ("Сколько всего измерений?", "Сколько всего"),
        ("How much data do I have?", "How much data"),
    ],
)
async def test_any_words_of_the_question_can_ask_for_the_number(
    client: AsyncClient, use_provider: UseProvider, question: str, words: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(count(words), explain))

    response = await ask(client, dataset_id, question=question)

    assert re.search("6 (?:измерений|measurements)", response.json()["answer"])


@pytest.mark.anyio
@pytest.mark.parametrize(
    "words", ["Сколько", "Сколько сахар", "Сколько сахар был вчера"]
)
async def test_how_much_glucose_does_not_ask_for_the_number(
    client: AsyncClient, use_provider: UseProvider, words: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    chosen = count(words, "yesterday")
    use_provider(ScriptedProvider(chosen, chosen, explain))

    response = await ask(client, dataset_id, question="Сколько сахар был вчера?")

    assert_no_values(response)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "choices",
    [[count("")] * 2, [count("how many")], [count("my sugar")] * 2],
    ids=["empty twice", "not in the question", "only glucose"],
)
async def test_a_number_that_the_question_does_not_ask_for_is_declined(
    client: AsyncClient, use_provider: UseProvider, choices: list[ToolRequests]
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    use_provider(ScriptedProvider(*choices, explain))

    assert_no_values(await ask(client, dataset_id, question="How is my sugar?"))


# --- The other metric ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("Сколько измерений за ноябрь?", "Сколько измерений"),
        ("Сколько раз я мерил сахар в ноябре?", "Сколько раз я мерил"),
        ("Сколько данных за ноябрь?", "Сколько данных"),
        ("Среднее число измерений за ноябрь", "Среднее"),
        ("Каково среднее количество замеров?", "среднее"),
        ("Средний сахар и сколько измерений за ноябрь?", "Средний"),
        ("How many readings in November?", "How many readings"),
        ("How many times did I test in November?", "How many times did I test"),
        ("Average number of measurements in November", "Average"),
        ("How many readings do I usually have?", "usually"),
        ("What's my average and how many readings is it based on?", "average"),
        ("What is my average reading count?", "average"),
    ],
)
async def test_the_average_is_no_answer_about_the_number(
    client: AsyncClient,
    use_provider: UseProvider,
    use_now: UseNow,
    question: str,
    words: str,
):
    use_now(NOW)
    dataset_id = await create_dataset(client, MEASUREMENTS)
    in_november = re.search("ноябр|November", question) is not None
    chosen = analyze("month", month=11) if in_november else analyze()
    [request] = chosen.requests
    arguments = request.arguments | {"metric_words": words}
    use_provider(
        ScriptedProvider(ToolRequests((ToolRequest(request.name, arguments),)), explain)
    )

    assert_no_values(await ask(client, dataset_id, question=question))


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "words"),
    [
        ("Какой средний сахар по всем замерам?", "средний"),
        ("Сколько в среднем показывал глюкометр?", "в среднем"),
        ("What do my readings average?", "average"),
        ("How many mmol/L is my average?", "average"),
    ],
)
async def test_the_average_of_measurements_is_still_an_average(
    client: AsyncClient, use_provider: UseProvider, question: str, words: str
):
    dataset_id = await create_dataset(client, MEASUREMENTS)
    [request] = analyze().requests
    arguments = request.arguments | {"metric_words": words}
    use_provider(
        ScriptedProvider(ToolRequests((ToolRequest(request.name, arguments),)), explain)
    )

    response = await ask(client, dataset_id, question=question)

    assert re.search("ммоль/л|mmol/L", response.json()["answer"])
