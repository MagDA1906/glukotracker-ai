"""What may be said about the number of measurements."""

import pytest

from app.services.assistant.explanations import Rule, insert_values
from app.services.assistant.facts import Fact
from app.services.assistant.tools import Metric
from tests.unit.explanations import broken, cleaned, facts_of, messages

RU = "Сколько измерений было в ноябре?"
EN = "How many readings did I have in November?"
WEEK_RU = "Сколько измерений за неделю?"
WEEK_EN = "How many tests in the last week?"
ALL_RU = "Сколько у меня измерений?"
ALL_EN = "How many readings do I have?"

IN_RU = "В ноябре ({period}) у вас {measurement_count}"
IN_EN = "In November ({period}) you have {measurement_count}"


def number(question: str, count: int = 2880) -> dict[str, Fact]:
    return facts_of(question, Metric.MEASUREMENT_COUNT, count=count)


@pytest.mark.parametrize(
    ("count", "russian", "english"),
    [
        (0, "0 измерений", "0 measurements"),
        (1, "1 измерение", "1 measurement"),
        (3, "3 измерения", "3 measurements"),
        (11, "11 измерений", "11 measurements"),
        (42494, "42494 измерения", "42494 measurements"),
    ],
)
def test_the_fact_is_the_number_with_its_noun(count: int, russian: str, english: str):
    for question, text in ((RU, russian), (EN, english)):
        facts = number(question, count)
        assert facts.keys() == {"period", "measurement_count"}
        assert facts["measurement_count"].text == text


@pytest.mark.parametrize(
    ("question", "answer", "text"),
    [
        (RU, f"{IN_RU}.", "В ноябре (1–30 ноября 2026 года) у вас 2880 измерений."),
        (
            EN,
            f"{IN_EN}.",
            "In November (1–30 November 2026) you have 2880 measurements.",
        ),
        (EN, "You had {measurement_count} in November ({period}).", None),
        (EN, "There were {measurement_count} in November ({period}).", None),
        (EN, "Your glucose data has {measurement_count} in November ({period}).", None),
        (
            RU,
            "Количество измерений глюкозы в ноябре ({period}): {measurement_count}.",
            None,
        ),
        (RU, "За ноябрь ({period}) всего {measurement_count} глюкозы.", None),
        (WEEK_RU, "За {period} у вас {measurement_count}.", None),
        (WEEK_EN, "For {period} you have {measurement_count}.", None),
        # What the real model wrote. "Over" is only wrong before the number.
        (WEEK_EN, "Over the last week ({period}), you have {measurement_count}.", None),
        (ALL_RU, "За всё время ({period}) у вас {measurement_count}.", None),
        (ALL_EN, "For all your data ({period}) you have {measurement_count}.", None),
    ],
)
def test_natural_answers_are_accepted(question: str, answer: str, text: str | None):
    facts = number(question)

    assert messages(question, answer, facts) == {}
    filled = insert_values(cleaned(question, answer, facts), facts)
    assert text is None or filled == text


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        # What the real model wrote.
        (RU, f"{IN_RU} измерений.", f"{IN_RU}."),
        (RU, f"{IN_RU} измерений глюкозы.", f"{IN_RU} глюкозы."),
        (RU, f"{IN_RU} замеров.", f"{IN_RU}."),
        (RU, f"{IN_RU} показаний глюкозы.", f"{IN_RU} глюкозы."),
        (RU, f"{IN_RU} данных о глюкозе.", f"{IN_RU}."),
        # It could mean "only".
        (RU, "Есть всего {measurement_count}.", "Есть {measurement_count}."),
        (RU, "Всего у вас {measurement_count}.", None),
        (EN, f"{IN_EN} measurements.", f"{IN_EN}."),
        (EN, f"{IN_EN} glucose readings.", f"{IN_EN}."),
        (EN, f"{IN_EN} data points.", f"{IN_EN}."),
        # Something else than measurements.
        (EN, f"{IN_EN} days.", None),
        (EN, f"{IN_EN} high readings.", None),
        (RU, f"{IN_RU} дней.", None),
    ],
)
def test_measurements_are_named_once(question: str, answer: str, expected: str | None):
    assert cleaned(question, answer, number(question)) == (expected or answer)


@pytest.mark.parametrize(
    ("question", "answer", "rule"),
    [
        # Another value.
        (
            EN,
            "In November ({period}) your average was {measurement_count}.",
            Rule.NAMES,
        ),
        (
            EN,
            "In November ({period}) your mean glucose is {measurement_count}.",
            Rule.NAMES,
        ),
        (
            RU,
            "В ноябре ({period}) средний сахар составил {measurement_count}.",
            Rule.NAMES,
        ),
        (RU, "В ноябре ({period}) максимум был {measurement_count}.", Rule.NAMES),
        (EN, f"{IN_EN} above the target range.", Rule.NAMES),
        (RU, f"{IN_RU} в целевом диапазоне.", Rule.NAMES),
        (EN, f"{IN_EN}. The data covers the period.", Rule.NAMES),
        (EN, "Your data in November ({measurement_count}): {period}.", Rule.NAMES),
        # A value of glucose, or the length of the period.
        (EN, "In November ({period}) your level was {measurement_count}.", Rule.NAMES),
        (
            EN,
            "In November ({period}) your blood sugar is {measurement_count}.",
            Rule.NAMES,
        ),
        (
            RU,
            "В ноябре ({period}) уровень сахара составил {measurement_count}.",
            Rule.NAMES,
        ),
        (
            RU,
            "В ноябре ({period}) значение глюкозы равно {measurement_count}.",
            Rule.NAMES,
        ),
        (RU, "Период ({period}) составил {measurement_count}.", Rule.NAMES),
        # Whether it is many or few.
        (EN, "In November ({period}) you have but {measurement_count}.", Rule.CLAIMS),
        (EN, "In November ({period}) you have over {measurement_count}.", Rule.CLAIMS),
        (EN, "In November ({period}) you have only {measurement_count}.", Rule.CLAIMS),
        (EN, "In November ({period}) you have just {measurement_count}.", Rule.CLAIMS),
        (RU, "В ноябре ({period}) у вас только {measurement_count}.", Rule.CLAIMS),
        (RU, "В ноябре ({period}) у вас лишь {measurement_count}.", Rule.CLAIMS),
        (EN, f"{IN_EN}, which is enough.", Rule.CLAIMS),
        (RU, f"{IN_RU}, это хорошо.", Rule.CLAIMS),
        (RU, f"{IN_RU}, это много.", Rule.COMPARISONS),
        (EN, "In November ({period}) you have no {measurement_count}.", Rule.CLAIMS),
        # Another number, or a rate.
        (EN, f"{IN_EN}%.", Rule.NUMBERS),
        (EN, f"{IN_EN} hours.", Rule.NUMBERS),
        (EN, f"{IN_EN} per day.", Rule.PERIODS),
        (RU, f"{IN_RU} в день.", Rule.PERIODS),
        (EN, "In November ({period}) you have 5 of {measurement_count}.", Rule.NUMBERS),
        # Another period.
        (EN, "In October ({period}) you have {measurement_count}.", Rule.PERIODS),
        # Left out.
        (EN, "You have {measurement_count}.", Rule.REFERENCES),
        (EN, "In November ({period}) you have measurements.", Rule.REFERENCES),
        (EN, f"{IN_EN}. Your average was {{average}}.", Rule.REFERENCES),
    ],
)
def test_false_answers_are_rejected(question: str, answer: str, rule: Rule):
    assert rule in broken(question, answer, number(question))


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            "What was my average in November?",
            "In November ({period}) the number of measurements was {average}.",
        ),
        (
            "Средний сахар в ноябре",
            "В ноябре ({period}) количество измерений составило {average}.",
        ),
        (
            "What was my average in November?",
            "In November ({period}) you have {average} measurements.",
        ),
        (
            "Средний сахар в ноябре",
            "В ноябре ({period}) средний составил {average}, это число измерений.",
        ),
    ],
)
def test_the_average_is_never_called_a_number_of_measurements(
    question: str, answer: str
):
    assert Rule.NAMES in broken(question, answer, facts_of(question))
