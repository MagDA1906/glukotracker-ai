"""What the model wrote is accepted only if every rule holds."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations

import pytest

from app.services.assistant.explanations import Rule, insert_values
from app.services.assistant.facts import Fact
from tests.unit.explanations import broken, cleaned, facts_of, messages

MEAN_RU = "Какой был средний сахар в ноябре?"
MEAN_EN = "What was my average in November?"
DATES_RU = "Средний сахар с 5 по 12 ноября"
DATES_EN = "My average from 5 to 12 November"
DAYS_RU = "Какая средняя глюкоза за последние 7 дней?"
DAYS_EN = "What was my average in the last 7 days?"
MONTH_RU = "Средний сахар с начала месяца"
MONTH_EN = "My average this month"
NIGHT_RU = "Средний сахар прошлой ночью"
NIGHT_EN = "What was my average last night?"
DATED_NIGHT = "Средний сахар ночью 5 ноября"
ALL_RU = "Какой у меня средний сахар?"
ALL_EN = "What is my average?"

GOOD = [
    (MEAN_RU, "В ноябре ({period}) средний уровень глюкозы составил {average}."),
    (MEAN_RU, "Средний уровень глюкозы составил {average} в ноябре ({period})."),
    (MEAN_RU, "{average} – это ваш средний уровень глюкозы за ноябрь ({period})."),
    (MEAN_RU, "За ноябрь ({period}) ваша глюкоза в среднем составила {average}."),
    (MEAN_EN, "In November ({period}) your average glucose was {average}."),
    (MEAN_EN, "Your average glucose was {average} in November ({period})."),
    (MEAN_EN, "Average glucose in November ({period}): {average}."),
    (DATES_RU, "За {period} средний уровень глюкозы составил {average}."),
    (DATES_EN, "Your average glucose for {period} was {average}."),
    (DAYS_RU, "За {period} средний уровень глюкозы составил {average}."),
    (DAYS_RU, "За последние 7 дней ({period}) средний сахар был {average}."),
    (DAYS_EN, "In the last 7 days ({period}), your mean glucose was {average}."),
    (MONTH_RU, "В этом месяце ({period}) средний уровень глюкозы – {average}."),
    (MONTH_RU, "С начала месяца ({period}) средний сахар составил {average}."),
    (MONTH_EN, "This month ({period}) your average glucose is {average}."),
    (DATED_NIGHT, "За {period} средний уровень глюкозы составил {average}."),
    (NIGHT_RU, "Прошлой ночью ({period}) средний уровень составил {average}."),
    (NIGHT_EN, "Last night ({period}) your average glucose was {average}."),
    (ALL_RU, "За всё время ({period}) средний уровень глюкозы составил {average}."),
    (ALL_RU, "За все данные ({period}) средний уровень глюкозы составил {average}."),
    (NIGHT_EN, "Your average glucose last night ({period}) was {average}."),
    (ALL_EN, "For all your data ({period}) the average glucose is {average}."),
]
# With a low Coverage as well.
GOOD_WITH_COVERAGE = [
    (MEAN_RU, f"{GOOD[0][1]} Данные охватывают только {{coverage}} периода."),
    (
        MEAN_RU,
        f"{GOOD[0][1]} При этом данные покрывают лишь {{coverage}} этого месяца.",
    ),
    (MEAN_EN, f"{GOOD[4][1]} The data covers only {{coverage}} of the period."),
    (MEAN_EN, f"{GOOD[4][1]} Only {{coverage}} of the period is covered by data."),
    (NIGHT_RU, f"{GOOD[16][1]} Данные охватывают только {{coverage}} ночи."),
    (NIGHT_EN, f"{GOOD[17][1]} The data covers only {{coverage}} of the night."),
]


def facts_for(question: str, answer: str) -> dict[str, Fact]:
    return facts_of(question, coverage="12" if "{coverage}" in answer else "96")


def test_there_are_enough_good_answers():
    russian = [answer for _, answer in GOOD if re.search("[а-я]", answer)]
    assert len(russian) >= 9
    assert len(GOOD) - len(russian) >= 9


@pytest.mark.parametrize(("question", "answer"), [*GOOD, *GOOD_WITH_COVERAGE])
def test_good_answer_is_accepted_and_filled(question: str, answer: str):
    facts = facts_for(question, answer)

    assert messages(question, answer, facts) == {}
    text = insert_values(cleaned(question, answer, facts), facts)
    assert "{" not in text
    assert all(fact.text in text for fact in facts.values())


REFERENCE = re.compile(r"\{(\w+)\}")


@dataclass(frozen=True)
class Damaged:
    how: str
    question: str
    answer: str
    # The answer before the damage.
    of: str


def swap(text: str, one: str, other: str) -> str:
    swapped = {one: other, other: one}
    return re.sub(
        "|".join(map(re.escape, swapped)),
        lambda match: swapped[match[0].lower()],
        text,
        flags=re.IGNORECASE,
    )


def damage(question: str, answer: str) -> Iterator[Damaged]:
    """Damage a good answer so that it says something false or incomplete."""
    references = list(dict.fromkeys(REFERENCE.findall(answer)))
    russian = re.search("[а-я]", answer) is not None

    def damaged(how: str, text: str) -> Damaged:
        assert text != answer
        return Damaged(how, question, text, answer)

    for name in references:
        yield damaged(f"without {name}", answer.replace(f"{{{name}}}", ""))
        yield damaged(f"7.2 for {name}", answer.replace(f"{{{name}}}", "7.2", 1))
        yield damaged(f"unknown for {name}", answer.replace(name, f"{name}x", 1))

    for first, second in combinations(references, 2):
        text = swap(answer, f"{{{first}}}", f"{{{second}}}")
        yield damaged(f"{first} and {second} swapped", text)

    claims = (
        [
            " Сахар вырос.",
            " Это больше половины времени.",
            " Так же было в октябре.",
            " Это из-за праздников.",
            " Это хороший результат.",
            " Обратитесь к врачу.",
            " Your data is {period}.",
            " Максимум был {average}.",
            " Это выше целевого диапазона.",
        ]
        if russian
        else [
            " Your glucose increased.",
            " That is more than half of the time.",
            " It was the same in October.",
            " This is because of the holidays.",
            " This is a good result.",
            " Talk to your doctor.",
            " Ваши данные: {period}.",
            " The maximum was {average}.",
            " That is above the target range.",
        ]
    )
    for claim in claims:
        yield damaged(f"with{claim}", answer + claim)
        # In a sentence that has a reference as well.
        joined = f"{answer.rstrip('.')},{claim.lower()}"
        yield damaged(f"joined with{claim}", joined)


DAMAGED = [
    damaged for good in [*GOOD, *GOOD_WITH_COVERAGE] for damaged in damage(*good)
]


@pytest.mark.parametrize(
    "damaged", DAMAGED, ids=[f"{d.how}: {d.answer[:40]}" for d in DAMAGED]
)
def test_damaged_answer_is_rejected(damaged: Damaged):
    facts = facts_for(damaged.question, damaged.of)

    assert broken(damaged.question, damaged.answer, facts)


@pytest.mark.parametrize(
    ("question", "answer", "rule"),
    [
        # References.
        (MEAN_EN, "In November ({period}) your average was {mean}.", Rule.REFERENCES),
        (
            MEAN_EN,
            "In November ({period}) your average was {{average}}.",
            Rule.REFERENCES,
        ),
        (
            MEAN_EN,
            "In November ({period}) your average was { average }.",
            Rule.REFERENCES,
        ),
        (MEAN_EN, "Your average was {average}.", Rule.REFERENCES),
        # Nobody told the model how much the data covers.
        (
            DAYS_RU,
            "За неделю средний сахар составил {average}. Данные охватывают весь период"
            " за {period}.",
            Rule.NAMES,
        ),
        (
            MEAN_EN,
            "In November ({period}) your average was {average}. The data covers all of"
            " it ({period}).",
            Rule.NAMES,
        ),
        (MEAN_EN, "The data covers only {coverage} of November.", Rule.REFERENCES),
        # Numbers.
        (
            MEAN_EN,
            "In November 2026 ({period}) your average was {average}.",
            Rule.NUMBERS,
        ),
        (DAYS_EN, "In the last 8 days your glucose ...", Rule.NUMBERS),
        (DAYS_EN, "In the last eight days your glucose ...", Rule.NUMBERS),
        (DAYS_RU, "За последние восемь дней вы ...", Rule.NUMBERS),
        (DAYS_EN, "In the last 14 days ({period}) ...", Rule.NUMBERS),
        (DAYS_EN, "In the last 14 days ({period}) ...", Rule.PERIODS),
        (MEAN_EN, "In November ({period}) it was {average} mg/dL 5.", Rule.NUMBERS),
        (MEAN_EN, "In November ({period}) the average was {average}%.", Rule.NUMBERS),
        (MEAN_RU, "Средний был {average} процента.", Rule.NUMBERS),
        (MEAN_RU, "Средний был {average}, почти восемь.", Rule.NUMBERS),
        (MEAN_EN, "In November ({period}) the average was {average}, ½.", Rule.NUMBERS),
        # What a value is called.
        (MEAN_EN, "The maximum was {average}.", Rule.NAMES),
        (MEAN_RU, "Самый высокий сахар был {average}.", Rule.NAMES),
        (MEAN_EN, "In November ({period}): {average}.", Rule.NAMES),
        (MEAN_EN, "Your average was {average}. {period} is the month.", Rule.NAMES),
        (MEAN_EN, "The average for {average} was {period}.", Rule.NAMES),
        (MEAN_EN, "Your average in November ({average})", Rule.NAMES),
        # Periods.
        (MEAN_EN, "In October ({period}) your average was {average}.", Rule.PERIODS),
        (MEAN_RU, "Средний сахар прошлой недели ({period}): {average}.", Rule.PERIODS),
        (MEAN_RU, "Показатели октября ({period}): средний {average}.", Rule.PERIODS),
        (MEAN_EN, "The daily average was {average}.", Rule.PERIODS),
        (MEAN_EN, "The average was {average} at night in November.", Rule.PERIODS),
        (NIGHT_EN, "Yesterday ({period}) your average was {average}.", Rule.PERIODS),
        (NIGHT_RU, "Вчера ночью ({period}) средний был {average}.", Rule.PERIODS),
        # Comparisons.
        (MEAN_EN, "The average was {average}, lower than last week.", Rule.COMPARISONS),
        (MEAN_RU, "Средний был {average}, ниже, чем обычно.", Rule.COMPARISONS),
        (MEAN_EN, "Your average rose to {average} in November.", Rule.COMPARISONS),
        (MEAN_RU, "Средний сахар вырос до {average} в ноябре.", Rule.COMPARISONS),
        (MEAN_EN, "Yes, the average was {average}.", Rule.COMPARISONS),
        (MEAN_RU, "Да, средний был {average}.", Rule.COMPARISONS),
        (MEAN_EN, "Your average was {average} most of the time.", Rule.COMPARISONS),
        (MEAN_RU, "Средний был {average} большую часть времени.", Rule.COMPARISONS),
        (MEAN_EN, "Your average was {average} all the time.", Rule.COMPARISONS),
        (MEAN_EN, "Every value was near the average, {average}.", Rule.COMPARISONS),
        (MEAN_RU, "Все значения были около среднего, {average}.", Rule.COMPARISONS),
        # Claims.
        (MEAN_EN, "The average was {average} due to stress.", Rule.CLAIMS),
        (MEAN_EN, "The average was {average}. That comes from stress.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {average} благодаря спорту.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {average}. Всё дело в спорте.", Rule.CLAIMS),
        (MEAN_EN, "The average was {average}, which is normal.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {average}, это норма.", Rule.CLAIMS),
        (MEAN_EN, "The average was not {average}.", Rule.CLAIMS),
        (MEAN_RU, "Средний был не {average}.", Rule.CLAIMS),
        (MEAN_EN, "The average was {average}, so take insulin.", Rule.CLAIMS),
        # Language.
        (MEAN_RU, "In November ({period}) the average was {average}.", Rule.LANGUAGE),
        (MEAN_EN, "В ноябре ({period}) средний был {average}.", Rule.LANGUAGE),
        (MEAN_EN, "In November ({period}) the 平均 was {average}.", Rule.LANGUAGE),
    ],
)
def test_broken_rule_is_named(question: str, answer: str, rule: Rule):
    assert rule in broken(question, answer, facts_of(question))


# Found in reviews. Many of them were accepted before.
IN_NOVEMBER = "In November ({period}) your average glucose was {average}"
IN_NOVEMBER_RU = "В ноябре ({period}) средний был {average}"
FALSE = [
    # Whether a value is in the range is no fact.
    (MEAN_EN, f"{IN_NOVEMBER}, above the target range."),
    (MEAN_EN, f"{IN_NOVEMBER}, within the target range."),
    (MEAN_EN, f"{IN_NOVEMBER}, outside the range."),
    (MEAN_RU, f"{IN_NOVEMBER_RU}, что выше целевого диапазона."),
    (MEAN_EN, "Above average: in November ({period}) the average was {average}."),
    # Another name for the value.
    (MEAN_EN, "In November ({period}) your average glucose peaked at {average}."),
    (MEAN_EN, "In November ({period}) your highest average was {average}."),
    (MEAN_RU, "В ноябре ({period}) самый высокий средний уровень был {average}."),
    (MEAN_EN, "In November ({period}) your minimum and average were {average}."),
    (MEAN_EN, f"{IN_NOVEMBER}. The peak was {{average}}."),
    # A part of a period, or what is around it.
    *(
        (MEAN_EN, f"{words} November ({{period}}) your average was {{average}}.")
        for words in (
            *("Before", "After", "In early", "At the end of", "Except in", "Until"),
            *("On the first of", "On the seventh of", "On the sixteenth of"),
        )
    ),
    *(
        (MEAN_RU, f"{words} ноября ({{period}}) средний был {{average}}.")
        for words in ("До", "После", "В начале", "В конце", "Пятого", "Седьмого")
    ),
    # Another period with real dates next to it.
    (MEAN_EN, f"{IN_NOVEMBER}. Last week it was {{average}} as well."),
    (MEAN_RU, "В ноябре ({period}), как и в октябре, средний был {average}."),
    # An addition without a value, whatever its words are.
    (MEAN_EN, f"{IN_NOVEMBER}, comfortably inside the target."),
    (MEAN_EN, f"{IN_NOVEMBER}, a sign of illness."),
    (MEAN_EN, f"{IN_NOVEMBER} under a lot of pressure."),
    (MEAN_EN, "Under pressure, your average in November ({period}) was {average}."),
    (MEAN_RU, f"{IN_NOVEMBER_RU}, видна усталость."),
    (MEAN_RU, "В ноябре ({period}), на фоне усталости, средний был {average}."),
    (MEAN_EN, f"{IN_NOVEMBER} in several cases."),
    (MEAN_EN, f"{IN_NOVEMBER}, a couple."),
    (MEAN_EN, f"{IN_NOVEMBER} at lunchtime."),
    # What is not in the data.
    (MEAN_EN, f"{IN_NOVEMBER}, based on insufficient data."),
    (MEAN_EN, f"{IN_NOVEMBER} with complete data."),
    *(
        (MEAN_EN, f"{IN_NOVEMBER}, {words}.")
        for words in (
            *("typical for prediabetes", "which is abnormal", "which is acceptable"),
            *("driven by the holidays", "which meets the target", "as a result of it"),
        )
    ),
    *(
        (MEAN_RU, f"{IN_NOVEMBER_RU}, {words}.")
        for words in (
            *("это преддиабет", "это неплохо", "за счёт спорта", "в результате диеты"),
            *("на фоне простуды", "в связи с болезнью", "данных недостаточно"),
        )
    ),
    # Another language in the same letters.
    (MEAN_EN, "Im November ({period}) ist average {average}."),
    (MEAN_EN, "En November ({period}) votre average est {average}."),
]


@pytest.mark.parametrize(("question", "answer"), FALSE)
def test_false_answer_is_rejected(question: str, answer: str):
    assert broken(question, answer, facts_of(question))


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (MEAN_EN, f"{IN_NOVEMBER}. The data does not cover {{coverage}}."),
        (MEAN_EN, f"{IN_NOVEMBER}. The data fails to cover {{coverage}} of it."),
        (MEAN_EN, f"{IN_NOVEMBER}. You were in range for {{coverage}}."),
        (MEAN_EN, f"{IN_NOVEMBER}. That is an average of {{coverage}}."),
        (MEAN_EN, f"{IN_NOVEMBER}. The data covers {{coverage}}, which is enough."),
        (MEAN_RU, f"{IN_NOVEMBER_RU}. Вы были выше диапазона {{coverage}} времени."),
        (MEAN_RU, f"{IN_NOVEMBER_RU}. Данные не охватывают {{coverage}} периода."),
        (MEAN_RU, f"{IN_NOVEMBER_RU}. Данные охватывают {{coverage}}, это мало."),
        (
            MEAN_EN,
            "In November ({period}) your average was {coverage}. The data covers only"
            " {average} of the period.",
        ),
        # Left out.
        (MEAN_EN, f"{IN_NOVEMBER}."),
    ],
)
def test_coverage_is_only_called_what_it_is(question: str, answer: str):
    assert broken(question, answer, facts_of(question, coverage="12"))


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            MEAN_EN,
            "In November ({period}) your average could not be calculated because there"
            " were too few measurements ({too_few}).",
        ),
        (MEAN_EN, "In November ({period}) there is not enough data ({too_few})."),
        (
            MEAN_RU,
            "В ноябре ({period}) данных недостаточно для расчёта среднего, так как было"
            " слишком мало измерений ({too_few}).",
        ),
    ],
)
def test_too_few_measurements_are_the_only_reason(question: str, answer: str):
    facts = facts_of(question, count=2)
    assert messages(question, answer, facts) == {}

    for word in ("because there were", "так как было"):
        invented = answer.replace(f"{word} too", "because of stress, too")
        invented = invented.replace(f"{word} слишком", "из-за стресса слишком")
        if invented != answer:
            assert Rule.CLAIMS in broken(question, invented, facts)


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (MEAN_EN, "In November ({period}) there were only {too_few}."),
        (MEAN_RU, "В ноябре ({period}) было только {too_few}."),
    ],
)
def test_too_few_measurements_have_to_be_called_so(question: str, answer: str):
    facts = facts_of(question, count=0)
    enough = "слишком мало для расчёта" if question == MEAN_RU else "too few"

    assert broken(question, answer, facts) == {Rule.CLAIMS}
    assert broken(question, f"{answer[:-1]}, {enough}.", facts) == set()


# What the real model wrote.
@pytest.mark.parametrize(
    "answer",
    [
        "In last week ({period}) your glucose data covers only {too_few} of the period,"
        " so the average cannot be determined.",
        "In last week ({period}) your glucose data covers only {too_few} measurements,"
        " which is too few to calculate the average.",
        "Last week ({period}) there were only {too_few}, so no average can be"
        " calculated.",
    ],
)
def test_natural_answers_about_too_few_measurements_are_accepted(answer: str):
    question = "What was my average last week?"

    assert messages(question, answer, facts_of(question, count=0)) == {}


@pytest.mark.parametrize(
    "answer", ["{aver*age*}", "{`average`}", "{average`}", "{ average}"]
)
def test_malformed_reference_is_not_repaired(answer: str):
    text = f"In November ({{period}}) your average was {answer}."

    assert Rule.REFERENCES in broken(MEAN_EN, text, facts_of(MEAN_EN))


def test_formatting_is_left_out():
    text = cleaned(MEAN_EN, "## In November\n**Average**: `{average}`  ", {})

    assert text == "In November\nAverage: {average}"


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (MEAN_EN, "It covers {coverage}% and", "It covers {coverage} and"),
        (MEAN_EN, "It was {average} mmol/L.", "It was {average}."),
        (MEAN_RU, "Средний {average} ммоль/л.", "Средний {average}."),
        # Another unit than that of the value.
        (MEAN_EN, "{average}%", None),
        (MEAN_EN, "{average} measurements", None),
        (MEAN_EN, "{average} ммоль/л", None),
        (MEAN_EN, "{coverage} mmol/L", None),
        (MEAN_EN, "{mean} mmol/L", None),
    ],
)
def test_only_a_unit_that_the_value_has_already_is_left_out(
    question: str, answer: str, expected: str | None
):
    facts = facts_of(question, coverage="12")

    assert cleaned(question, answer, facts) == (expected or answer)


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (
            MEAN_EN,
            "There were only {too_few} measurements.",
            "There were only {too_few}.",
        ),
        (MEAN_EN, "There was {too_few} measurement.", "There was {too_few}."),
        (MEAN_RU, "Было {too_few} измерений.", "Было {too_few}."),
        (MEAN_EN, "There were {too_few} readings.", "There were {too_few}."),
        (MEAN_RU, "Было {too_few} замеров.", "Было {too_few}."),
        (MEAN_EN, "It was {average} measurements.", None),
        (MEAN_EN, "It covers {too_few} of the period.", "It covers {too_few}."),
        (MEAN_RU, "Есть {too_few} измерения периода.", "Есть {too_few}."),
        (MEAN_EN, "There were {too_few} days.", None),
        (MEAN_EN, "It covers {coverage} of the period.", None),
    ],
)
def test_measurements_are_named_once(question: str, answer: str, expected: str | None):
    facts = facts_of(question, count=0)

    assert cleaned(question, answer, facts) == (expected or answer)


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (DAYS_RU, "За последние 7 дней ({period}) вы", "За {period} вы"),
        (DAYS_EN, "In the last 7 days ({period}), you", "In {period}, you"),
        (DAYS_EN, "So in the last seven days ({period}).", "So in {period}."),
        (DATES_RU, "С 5 по 12 ноября ({period}) средний", "За {period} средний"),
        (DATES_EN, "It was from 5 to 12 November ({period})", "It was for {period}"),
        ("My average in 2025", "In 2025 ({period}) the", "For {period} the"),
        (DATED_NIGHT, "Ночью 5 ноября ({period}) был", "За {period} был"),
        (DATED_NIGHT, "В ночь на 5 ноября ({period}) был", "За {period} был"),
        # Another preposition, which would then stand before the dates.
        (DATES_RU, "До 5 ноября ({period}) средний", None),
        ("My average on 5 November", "Before 5 November ({period}) the", None),
        ("My average on 5 November", "Half of 5 November ({period})", None),
        # Another period, no reference, or a name without a number.
        (DAYS_RU, "За последние 8 дней ({period}) вы", None),
        (DAYS_EN, "In the last 7 weeks ({period}), you", None),
        (DATES_RU, "С 5 по 13 ноября ({period}) средний", None),
        (NIGHT_RU, "Прошлой ночью ({period}) средний", None),
        (DATED_NIGHT, "Ночью 6 ноября ({period}) был", None),
        (MEAN_EN, "In November ({period}) your", None),
    ],
)
def test_only_the_own_name_of_a_period_is_left_out(
    question: str, answer: str, expected: str | None
):
    assert cleaned(question, answer, facts_of(question)) == (expected or answer)


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (MEAN_RU, "В ноябре средний", "В ноябре ({period}) средний"),
        (MEAN_EN, "{average} in November.", "{average} in November ({period})."),
        ("Сахар вчера", "Вчера средний", "Вчера ({period}) средний"),
        (NIGHT_EN, "It was last night:", "It was last night ({period}):"),
        (ALL_RU, "Средний за всё время:", "Средний за всё время ({period}):"),
        (MONTH_EN, "This month, your", "This month ({period}), your"),
        # A name with a number is what the reference has.
        (DAYS_RU, "За последние 7 дней вы", "За {period} вы"),
        ("Сахар за 48 часов", "Он за последние 48 часов", "Он за {period}"),
        ("Сахар за неделю", "За неделю средний", "За {period} средний"),
        (DAYS_EN, "In the last seven days you", "In {period} you"),
        (DATES_EN, "From 5 to 12 November the", "For {period} the"),
        (DATED_NIGHT, "Средний за ночь 5 ноября был", "Средний за {period} был"),
        # What the real model wrote, told to write "за {period}".
        (DATES_RU, "Средний за 5 по 12 ноября был", "Средний за {period} был"),
        (DATES_RU, "Средний за с 5 по 12 ноября был", "Средний за {period} был"),
        ("Сахар в 2025 году", "В за 2025 год средний", "За {period} средний"),
        (DATES_RU, "Он за период за 5–12 ноября", "Он за {period}"),
        (
            "My average from 28 December to 3 January 2026",
            "For 28 December to 3 January 2026 ({period}) it",
            "For {period} it",
        ),
        (DAYS_EN, "For the period for {period} it", "For {period} it"),
        # The name of its kind in the tool, which the model wrote.
        (DAYS_EN, "For past_days your", "For {period} your"),
        (DAYS_EN, "In past_days ({period}) your", "In {period} your"),
        ("My average for the last year", "For past_years it", "For {period} it"),
        (DAYS_RU, "За past_days средний", "За {period} средний"),
        # "Last week" is another period, but its name gives way to the reference.
        (DAYS_EN, "For last week your", "For {period} your"),
        ("My average for the last month", "For last month ({period})", "For {period}"),
        ("My average last week", "In last week your", "Last week ({period}) your"),
        ("Сахар за месяц", "За прошлый месяц средний", "За {period} средний"),
        ("Сахар за месяц", "За прошлый месяц за {period} он", "За {period} он"),
        ("Сахар за неделю", "Он за прошлую неделю ({period})", "Он за {period}"),
        ("Сахар за год", "За прошлый год средний", "За {period} средний"),
        ("My average in 2025", "for 2025 ({period}) the", "For {period} the"),
        (
            "My average yesterday",
            "It was in yesterday.",
            "It was yesterday ({period}).",
        ),
    ],
)
def test_dates_are_added_to_the_own_name_of_the_period(
    question: str, answer: str, expected: str
):
    assert cleaned(question, answer, facts_of(question)) == expected


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (MEAN_EN, "In October your average was {average}."),
        (MEAN_EN, "In November 2024 your average was {average}."),
        (MEAN_EN, "Your average was {average}."),
        (MEAN_EN, "In November () your average was {average}."),
        (MEAN_EN, "Before November your average was {average}."),
        (MEAN_EN, "At the end of November your average was {average}."),
        (MEAN_EN, "Every day in November your average was {average}."),
        (MEAN_EN, "In November, and in October, your average was {average}."),
        (DAYS_EN, "In the last 8 days your average was {average}."),
        (DAYS_EN, "Last week your average was {average}."),
        (DAYS_EN, "For last month your average was {average}."),
        ("My average last week", "For the last week your average was {average}."),
        ("Средний сахар за неделю", "За прошлый месяц средний был {average}."),
        ("Средний сахар за 10 дней", "За прошлую неделю средний был {average}."),
        ("Средний сахар на прошлой неделе", "За неделю средний был {average}."),
        (DAYS_EN, "In half of the last 7 days your average was {average}."),
        (DAYS_EN, "Before the last 7 days your average was {average}."),
        (DAYS_RU, "Каждый час за последние 7 дней средний сахар был {average}."),
        (DATES_RU, "До 5 ноября средний сахар был {average}."),
        ("My average on 5 November", "Before 5 November your average was {average}."),
    ],
)
def test_dates_are_never_added_to_make_a_false_period_right(question: str, answer: str):
    assert broken(question, answer, facts_of(question))


WEEK_EN = "What was my average last week?"
WEEK_RU = "Средний сахар на прошлой неделе"
IN_WEEK = "Last week ({period}) your average glucose was {average}."


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        # What is said of the period.
        (WEEK_EN, "For part of last week ({period}) your average was {average}."),
        (WEEK_EN, "Part of last week your average was {average}."),
        (WEEK_RU, "За часть прошлой недели ({period}) средний сахар был {average}."),
        (MEAN_EN, "This November ({period}) your average was {average}."),
        (DATED_NIGHT, "Прошлой ночью средний сахар составил {average}."),
        (DATED_NIGHT, "Прошлой ночью ({period}) средний сахар составил {average}."),
        (DATED_NIGHT, "Сегодня ночью ({period}) средний сахар составил {average}."),
        # Of the value.
        (WEEK_EN, "Last week ({period}) your average was a perfect {average}."),
        (WEEK_EN, "Last week ({period}) your average was an awful {average}."),
        (WEEK_EN, "Last week ({period}) your average fasting glucose was {average}."),
        (WEEK_RU, "На прошлой неделе ({period}) средний сахар ужасный: {average}."),
        (WEEK_RU, "На прошлой неделе ({period}) средний сахар натощак – {average}."),
        (WEEK_EN, "Last week ({period}) your average was {average}, the target."),
        (WEEK_EN, "Last week ({period}) your average time was {average}."),
        (WEEK_RU, "На прошлой неделе ({period}) средний процент составил {average}."),
        (WEEK_RU, "На прошлой неделе ({period}) средний сахар {average}, это предел."),
        # Of more than the period.
        (WEEK_RU, "С прошлой недели ({period}) средний сахар был {average}."),
        (MEAN_RU, "С ноября ({period}) средний сахар был {average}."),
        (MEAN_EN, "By November ({period}) your average was {average}."),
        # Of the Coverage.
        (WEEK_EN, f"{IN_WEEK} The data covers the period minus {{coverage}}."),
        (WEEK_EN, f"{IN_WEEK} The data covers the period, leaving out {{coverage}}."),
        (WEEK_EN, f"{IN_WEEK} The data covers only {{coverage}} of the year."),
        (WEEK_EN, f"{IN_WEEK} The data covers an ample {{coverage}} of the period."),
        (
            WEEK_RU,
            "На прошлой неделе ({period}) средний сахар был {average}."
            " Остается охватить {coverage} периода.",
        ),
        # Without a value.
        (WEEK_EN, "Last week ({period}) your average was in range: {too_few}."),
        (WEEK_EN, "Last week ({period}) the maximum was reached: {too_few}."),
        (WEEK_EN, "Last week ({period}) your average glucose was {too_few}."),
        (WEEK_RU, "На прошлой неделе ({period}) средний сахар составил {too_few}."),
        (WEEK_EN, "Last week ({period}) your average was fantastic: {too_few}."),
    ],
)
def test_nothing_is_added_in_any_words(question: str, answer: str):
    facts = facts_of(
        question,
        coverage="12" if "{coverage}" in answer else "96",
        count=2 if "{too_few}" in answer else 8640,
    )

    assert broken(question, answer, facts)


@pytest.mark.parametrize(
    ("question", "unit"),
    [
        *((WEEK_EN, "week"), (WEEK_EN, "period"), (MEAN_EN, "month")),
        *((NIGHT_EN, "night"), (DAYS_EN, "week"), ("My average in 2025", "year")),
        *(("My average yesterday", "day"), ("My average on 5 November", "day")),
        ("My average for the last year", "year"),
    ],
)
def test_coverage_is_that_of_the_period(question: str, unit: str):
    facts = facts_of(question, coverage="12")
    answer = "For {period} your average glucose was {average}."
    if "exact dates" in facts["period"].meaning:
        name = re.search(r'"(.+)"', facts["period"].meaning)
        assert name is not None
        answer = f"Your average glucose {name[1]} was {{average}}."

    covered = " The data covers only {coverage} of the "
    assert messages(question, f"{answer}{covered}{unit}.", facts) == {}
    assert broken(question, f"{answer}{covered}decade.", facts)
    other = "year" if unit != "year" else "week"
    assert broken(question, f"{answer}{covered}{other}.", facts)


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (MEAN_EN, "{" * 20_000),
        (MEAN_EN, "in the " * 10_000),
        (MEAN_EN, "In November ({period}) average {average} than " * 400),
        (MEAN_RU, "время в целевом диапазоне " * 2_000),
        (MEAN_EN, "it was the " * 5_000 + "peak {average}"),
        (MEAN_EN, "{average}, and " * 1_000),
        (MEAN_EN, "The average was {average}. " * 1_000),
        (DAYS_EN, "In the last 7 days ({period}) " * 400),
        (DAYS_EN, "In the last 7 days and " * 400),
    ],
    ids=[
        *("braces", "words", "references", "labels"),
        *("known words", "clauses", "sentences", "names", "names without dates"),
    ],
)
def test_answer_of_a_model_that_repeats_itself_is_checked_quickly(
    question: str, answer: str
):
    assert broken(question, answer, facts_of(question))


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (MEAN_EN, "Your average in November ({average})", '"was {average}"'),
        (DAYS_EN, "In the last 8 days you", 'Call the period only "for {period}"'),
        (MEAN_EN, "In November ({period})", "{average}"),
    ],
)
def test_model_is_told_what_to_write_instead(question: str, answer: str, expected: str):
    found = messages(question, answer, facts_of(question))

    assert any(expected in message for told in found.values() for message in told)
