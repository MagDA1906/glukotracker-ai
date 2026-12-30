"""What the model wrote is accepted only if every rule holds."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations

import pytest

from app.services.assistant.explanations import Rule, insert_values
from tests.unit.explanations import broken, cleaned, facts_of, glucose, messages

MEAN_RU = "Какой был средний сахар в ноябре?"
MEAN_EN = "What was my average in November?"
COMPARED_RU = "Был ли средний сахар в ноябре выше, чем на прошлой неделе?"
COMPARED_EN = "Was my average in November higher than last week?"
IN_RU = "Какой процент времени я был в диапазоне в ноябре?"
IN_EN = "What percentage of the time was I in range in November?"
IN_COMPARED_RU = "Сравни процент времени в диапазоне в ноябре и на прошлой неделе"
IN_COMPARED_EN = "Compare my time in range in November and last week"
BELOW_HOURS_RU = "Сколько часов я был ниже диапазона в ноябре?"
ABOVE_HOURS_EN = "How long was I above the target range in November?"
OUTSIDE_RU = "Сколько процентов времени я был вне диапазона за последние 7 дней?"
OUTSIDE_EN = "What percentage of the time was I outside the range in the last 7 days?"
EXTREMES_RU = "Минимум и максимум с начала месяца"
EXTREMES_EN = "My lowest and highest glucose this month"
GENERAL_RU = "Какой был сахар в ноябре?"
GENERAL_EN = "How was my glucose last week?"
GENERAL_COMPARED_RU = "Сравни ноябрь с прошлой неделей"
GENERAL_COMPARED_EN = "Compare November with last week"
COUNT_RU = "Сколько у меня измерений в ноябре?"
COUNT_EN = "How many measurements do I have in November?"
DATA_EN = "What period does my data cover?"
DATA_RU = "За какой период у меня есть данные?"
DATES_RU = "Средний сахар с 5 по 12 ноября"
DATES_EN = "My average from 5 to 12 November"
ALL_RU = "Какой у меня средний сахар?"

GOOD = [
    (MEAN_RU, "В ноябре ({p1}) средний уровень глюкозы составил {p1_mean}."),
    (MEAN_RU, "Средний уровень глюкозы составил {p1_mean} в ноябре ({p1})."),
    (MEAN_RU, "{p1_mean} – это ваш средний уровень глюкозы за ноябрь ({p1})."),
    (MEAN_EN, "In November ({p1}) your average glucose was {p1_mean}."),
    (MEAN_EN, "Your average glucose was {p1_mean} in November ({p1})."),
    (MEAN_EN, "Average glucose in November ({p1}): {p1_mean}."),
    (
        COMPARED_RU,
        "В ноябре ({p1}) средний уровень глюкозы составил {p1_mean}. Это"
        " {p1_mean_than_p2}, чем на прошлой неделе ({p2}): тогда средний уровень был"
        " {p2_mean}.",
    ),
    (
        COMPARED_RU,
        "На прошлой неделе ({p2}) средний уровень был {p2_mean}, а в ноябре ({p1}) он"
        " составил {p1_mean}. Это {p1_mean_than_p2}, чем на прошлой неделе.",
    ),
    (
        COMPARED_EN,
        "In November ({p1}) your average glucose was {p1_mean}. That is"
        " {p1_mean_than_p2} than last week ({p2}): last week the average was"
        " {p2_mean}.",
    ),
    (
        COMPARED_EN,
        "Last week ({p2}) your average glucose was {p2_mean}. In November ({p1}) it"
        " was {p1_mean}, which is {p1_mean_than_p2} than last week.",
    ),
    (
        IN_RU,
        "В ноябре ({p1}) время в целевом диапазоне ({limits}) составило"
        " {p1_in_range_percentage}.",
    ),
    (
        IN_EN,
        "In November ({p1}), your glucose was within the target range ({limits}) for"
        " {p1_in_range_percentage} of the time.",
    ),
    (
        IN_EN,
        "For {p1_in_range_percentage} of the time you were in the target range"
        " ({limits}) in November ({p1}).",
    ),
    (
        IN_COMPARED_RU,
        "В ноябре ({p1}) доля времени в целевом диапазоне с пределами {limits}"
        " составила {p1_in_range_percentage}. На прошлой неделе ({p2}) эта доля была"
        " {p2_in_range_percentage}, при этом данные охватывают только {p2_coverage}"
        " периода. По сравнению с прошлой неделей, время в целевом диапазоне в ноябре"
        " было {p1_in_range_than_p2}.",
    ),
    (
        IN_COMPARED_EN,
        "In November ({p1}) you were in the target range ({limits}) for"
        " {p1_in_range_percentage} of the time. That is {p1_in_range_than_p2} than last"
        " week ({p2}), when it was {p2_in_range_percentage}. Last week's data covers"
        " only {p2_coverage} of the period.",
    ),
    (
        BELOW_HOURS_RU,
        "В ноябре ({p1}) вы были ниже целевого диапазона ({limits})"
        " {p1_below_range_duration}.",
    ),
    (
        ABOVE_HOURS_EN,
        "In November ({p1}) you were above the target range ({limits}) for"
        " {p1_above_range_duration}.",
    ),
    (
        OUTSIDE_RU,
        "За {p1} вы были ниже целевого диапазона ({limits})"
        " {p1_below_range_percentage} времени, а выше – {p1_above_range_percentage}.",
    ),
    (
        OUTSIDE_RU,
        "В последние 7 дней ({p1}) время вне целевого диапазона ({limits}) составило:"
        " ниже {limits} — {p1_below_range_percentage}, выше {limits} —"
        " {p1_above_range_percentage}.",
    ),
    (
        OUTSIDE_EN,
        "For {p1}, your glucose was outside the target range ({limits}) with"
        " {p1_below_range_percentage} below and {p1_above_range_percentage} above.",
    ),
    (
        EXTREMES_RU,
        "В этом месяце ({p1}) минимальный уровень составил {p1_minimum}, а"
        " максимальный – {p1_maximum}.",
    ),
    (
        EXTREMES_RU,
        "Самый низкий сахар был {p1_minimum}, самый высокий – {p1_maximum}. Это"
        " данные за этот месяц ({p1}).",
    ),
    (
        EXTREMES_EN,
        "This month ({p1}) your lowest glucose was {p1_minimum} and your highest was"
        " {p1_maximum}.",
    ),
    (
        GENERAL_RU,
        "В ноябре ({p1}) средний уровень глюкозы составил {p1_mean}, минимальный –"
        " {p1_minimum}, максимальный – {p1_maximum}. Время в целевом диапазоне"
        " ({limits}) составило {p1_in_range_percentage}, время ниже диапазона –"
        " {p1_below_range_percentage}, время выше диапазона –"
        " {p1_above_range_percentage}.",
    ),
    (
        GENERAL_EN,
        "Last week ({p1}) your average glucose was {p1_mean}. The minimum was"
        " {p1_minimum} and the maximum was {p1_maximum}. Your time in the target range"
        " ({limits}) was {p1_in_range_percentage}, with {p1_below_range_percentage}"
        " below the range and {p1_above_range_percentage} above.",
    ),
    (
        GENERAL_COMPARED_RU,
        "В ноябре ({p1}) средний уровень глюкозы составил {p1_mean}. Это"
        " {p1_mean_than_p2}, чем на прошлой неделе ({p2}): тогда средний уровень был"
        " {p2_mean}. В ноябре время в целевом диапазоне ({limits}) составило"
        " {p1_in_range_percentage}. Это {p1_in_range_than_p2}, чем на прошлой неделе:"
        " тогда оно было {p2_in_range_percentage}. Данные за прошлую неделю охватывают"
        " только {p2_coverage} периода.",
    ),
    (
        GENERAL_COMPARED_EN,
        "In November ({p1}) your average glucose was {p1_mean}. That is"
        " {p1_mean_than_p2} than last week ({p2}): last week the average was"
        " {p2_mean}. In November you were in the target range ({limits}) for"
        " {p1_in_range_percentage} of the time, which is {p1_in_range_than_p2} than"
        " last week, when you were in range for {p2_in_range_percentage}. Last week's"
        " data covers only {p2_coverage} of the period.",
    ),
    (
        IN_COMPARED_RU,
        "В ноябре ({p1}) процент времени в целевом диапазоне ({limits}) составил"
        " {p1_in_range_percentage}. На прошлой неделе ({p2}) этот показатель был"
        " {p2_in_range_percentage}, но данные охватывают только {p2_coverage} этой"
        " недели. Время в целевом диапазоне в ноябре {p1_in_range_than_p2}, чем на"
        " прошлой неделе.",
    ),
    (
        IN_COMPARED_EN,
        "Compared with last week ({p2}), in November ({p1}) the time in the target"
        " range ({limits}) was {p1_in_range_than_p2}. It was {p1_in_range_percentage}"
        " in November, and last week it was {p2_in_range_percentage}. Only"
        " {p2_coverage} of the period is covered by data.",
    ),
    (COUNT_RU, "В ноябре ({p1}) у вас {p1_measurement_count}."),
    (COUNT_EN, "In November ({p1}) you have {p1_measurement_count}."),
    (DATA_RU, "Ваши данные охватывают время {data_range}."),
    (DATA_EN, "Your data covers the time {data_range}."),
    (DATES_RU, "За {p1} средний уровень глюкозы составил {p1_mean}."),
    (DATES_EN, "Your average glucose for {p1} was {p1_mean}."),
    (ALL_RU, "За все данные ({p1}) средний уровень глюкозы составил {p1_mean}."),
]


def test_there_are_enough_good_answers():
    russian = [answer for _, answer in GOOD if re.search("[а-я]", answer)]
    of_two_periods = [answer for _, answer in GOOD if "{p2}" in answer]
    assert len(russian) >= 10
    assert len(GOOD) - len(russian) >= 10
    assert len(of_two_periods) >= 6


@pytest.mark.parametrize(("question", "answer"), GOOD)
def test_good_answer_is_accepted_and_filled(question: str, answer: str):
    facts = facts_of(question)

    assert messages(question, answer, facts) == {}
    text = insert_values(answer, facts)
    assert "{" not in text
    assert all(fact.text in text for fact in facts.values())


REFERENCE = re.compile(r"\{(\w+)\}")
# In every case it stands in: the names of the two periods of the questions above.
NAMES = [
    ("в ноябре", "на прошлой неделе"),
    ("in november", "last week"),
]


@dataclass(frozen=True)
class Damaged:
    how: str
    question: str
    answer: str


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
        return Damaged(how, question, text)

    for name in references:
        yield damaged(f"without {name}", answer.replace(f"{{{name}}}", ""))
        yield damaged(f"7.2 for {name}", answer.replace(f"{{{name}}}", "7.2", 1))
        yield damaged(f"unknown for {name}", answer.replace(name, f"{name}x", 1))

    for first, second in combinations(references, 2):
        text = swap(answer, f"{{{first}}}", f"{{{second}}}")
        yield damaged(f"{first} and {second} swapped", text)

    for one, other in NAMES:
        if "{p2}" in answer and one in answer.lower() and other in answer.lower():
            yield damaged("names of the periods swapped", swap(answer, one, other))

    for name in references:
        if name.endswith("percentage"):
            of_period = " всего периода" if russian else " of the period"
            text = answer.replace(" of the time", "").replace(" времени", "")
            text = text.replace(f"{{{name}}}", f"{{{name}}}{of_period}")
            yield damaged(f"{name}{of_period}", text)

    claims = (
        [
            " Сахар вырос.",
            " Это больше половины времени.",
            " Так же было в октябре.",
            " Это из-за праздников.",
            " Это хороший результат.",
            " Обратитесь к врачу.",
            " Your data is {p1}.",
        ]
        if russian
        else [
            " Your glucose increased.",
            " That is more than half of the time.",
            " It was the same in October.",
            " This is because of the holidays.",
            " This is a good result.",
            " Talk to your doctor.",
            " Ваши данные: {p1}.",
        ]
    )
    for claim in claims:
        yield damaged(f"with{claim}", answer + claim)
        # In a sentence that has a reference as well.
        joined = f"{answer.rstrip('.')},{claim.lower()}"
        yield damaged(f"joined with{claim}", joined)


DAMAGED = [damaged for good in GOOD for damaged in damage(*good)]


@pytest.mark.parametrize(
    "damaged", DAMAGED, ids=[f"{d.how}: {d.answer[:40]}" for d in DAMAGED]
)
def test_damaged_answer_is_rejected(damaged: Damaged):
    facts = facts_of(damaged.question)

    assert broken(damaged.question, damaged.answer, facts)


@pytest.mark.parametrize(
    ("question", "answer", "rule"),
    [
        # 1. References.
        (MEAN_EN, "In November ({p1}) your average was {p2_mean}.", Rule.REFERENCES),
        (MEAN_EN, "In November ({p1}) your average was {{p1_mean}}.", Rule.REFERENCES),
        (MEAN_EN, "In November ({p1}) your average was { p1_mean }.", Rule.REFERENCES),
        (MEAN_EN, "In November ({p1}) your average was p1_mean.", Rule.REFERENCES),
        (MEAN_EN, "In November your average was {p1_mean}.", Rule.REFERENCES),
        # 2. Numbers.
        (MEAN_EN, "In November 2026 ({p1}) your average was {p1_mean}.", Rule.NUMBERS),
        (OUTSIDE_EN, "In the last 7 days your glucose ...", Rule.NUMBERS),
        (OUTSIDE_EN, "In the last seven days your glucose ...", Rule.NUMBERS),
        (OUTSIDE_RU, "За последние семь дней вы ...", Rule.NUMBERS),
        (OUTSIDE_EN, "In the last 14 days ({p1}) ...", Rule.NUMBERS),
        (OUTSIDE_EN, "In the last 14 days ({p1}) ...", Rule.PERIODS),
        (
            MEAN_EN,
            "In November ({p1}) the average was {p1_mean} mg/dL 5.",
            Rule.NUMBERS,
        ),
        (MEAN_EN, "In November ({p1}) the average was {p1_mean}%.", Rule.NUMBERS),
        (IN_RU, "... в диапазоне {p1_in_range_percentage} процента", Rule.NUMBERS),
        (MEAN_RU, "В ноябре ({p1}) средний был {p1_mean}, почти восемь.", Rule.NUMBERS),
        (MEAN_EN, "In November ({p1}) the average was {p1_mean}, or ½.", Rule.NUMBERS),
        # 3. What a value is called.
        (EXTREMES_EN, "The average was {p1_minimum}.", Rule.NAMES),
        (EXTREMES_EN, "This month: {p1_minimum} and {p1_maximum}.", Rule.NAMES),
        (MEAN_EN, "Your average was {p1_mean}. {p1} is the month.", Rule.NAMES),
        (
            IN_EN,
            "In November ({p1}) you were in range for {p1_in_range_percentage}, and"
            " that is {limits}.",
            Rule.NAMES,
        ),
        (
            IN_EN,
            "For {p1_in_range_percentage} you were in the range ({limits}) for {p1}.",
            Rule.NAMES,
        ),
        # 4. Periods.
        (MEAN_EN, "In October ({p1}) your average was {p1_mean}.", Rule.PERIODS),
        (MEAN_RU, "Средний сахар прошлой недели ({p1}): {p1_mean}.", Rule.PERIODS),
        (MEAN_RU, "Показатели октября ({p1}): средний {p1_mean}.", Rule.PERIODS),
        (MEAN_EN, "In November ({p1}) the daily average was {p1_mean}.", Rule.PERIODS),
        (MEAN_EN, "The average was {p1_mean} at night in November.", Rule.PERIODS),
        (
            COMPARED_EN,
            "In November ({p1}) and last week ({p2}) the average was {p1_mean}.",
            Rule.PERIODS,
        ),
        # Last week was not higher than November.
        (
            COMPARED_EN,
            "Last week ({p2}) the average was {p2_mean}. That is {p1_mean_than_p2} than"
            " in November ({p1}).",
            Rule.PERIODS,
        ),
        (
            COMPARED_RU,
            "На прошлой неделе ({p2}) средний был {p2_mean}. Это {p1_mean_than_p2}, чем"
            " в ноябре ({p1}).",
            Rule.PERIODS,
        ),
        (
            COMPARED_EN,
            "In November ({p1}) the average was {p1_mean}, {p1_mean_than_p2}.",
            Rule.PERIODS,
        ),
        # 5. Comparisons.
        (
            COMPARED_EN,
            "In November ({p1}) the average was {p1_mean}, lower than last week.",
            Rule.COMPARISONS,
        ),
        (
            COMPARED_RU,
            "В ноябре ({p1}) средний был ниже, {p1_mean}, чем на прошлой неделе.",
            Rule.COMPARISONS,
        ),
        (MEAN_EN, "Your average rose to {p1_mean} in November.", Rule.COMPARISONS),
        (MEAN_RU, "Средний сахар вырос до {p1_mean} в ноябре.", Rule.COMPARISONS),
        (COMPARED_EN, "Yes, the average was {p1_mean}.", Rule.COMPARISONS),
        (COMPARED_RU, "Да, средний был {p1_mean}.", Rule.COMPARISONS),
        (MEAN_EN, "Your average was {p1_mean} most of the time.", Rule.COMPARISONS),
        (MEAN_RU, "Средний был {p1_mean} большую часть времени.", Rule.COMPARISONS),
        (MEAN_EN, "The average {p1_mean} is above average.", Rule.COMPARISONS),
        (IN_EN, "You were in range all the time: {limits}.", Rule.COMPARISONS),
        (IN_EN, "Every value was in the range ({limits}).", Rule.COMPARISONS),
        (IN_RU, "Все значения были в диапазоне ({limits}).", Rule.COMPARISONS),
        # 6. Shares of the covered time.
        (IN_EN, "In range: {p1_in_range_percentage} of the period.", Rule.SHARES),
        (IN_EN, "In range: {p1_in_range_percentage} of November.", Rule.SHARES),
        (IN_RU, "В диапазоне {p1_in_range_percentage} периода.", Rule.SHARES),
        (IN_RU, "В диапазоне {p1_in_range_percentage} всего месяца.", Rule.SHARES),
        (IN_RU, "В диапазоне {p1_in_range_percentage} ноября.", Rule.SHARES),
        (
            IN_EN,
            "The percentage of the month in range was {p1_in_range_percentage}.",
            Rule.SHARES,
        ),
        (IN_EN, "{p1_in_range_percentage} of your measurements.", Rule.SHARES),
        (IN_RU, "В диапазоне {p1_in_range_percentage} измерений.", Rule.SHARES),
        # 7. Claims.
        (MEAN_EN, "The average was {p1_mean} due to stress.", Rule.CLAIMS),
        (MEAN_EN, "The average was {p1_mean}. That comes from stress.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {p1_mean} благодаря спорту.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {p1_mean}. Всё дело в спорте.", Rule.CLAIMS),
        (MEAN_EN, "The average was {p1_mean}, which is normal.", Rule.CLAIMS),
        (MEAN_RU, "Средний был {p1_mean}, это норма.", Rule.CLAIMS),
        (MEAN_EN, "The average was not {p1_mean}.", Rule.CLAIMS),
        (MEAN_RU, "Средний был не {p1_mean}.", Rule.CLAIMS),
        (MEAN_EN, "The average was {p1_mean}, so take insulin.", Rule.CLAIMS),
        # 8. Language.
        (MEAN_RU, "In November ({p1}) the average was {p1_mean}.", Rule.LANGUAGE),
        (MEAN_EN, "В ноябре ({p1}) средний был {p1_mean}.", Rule.LANGUAGE),
        (MEAN_EN, "In November ({p1}) the 平均 was {p1_mean}.", Rule.LANGUAGE),
    ],
)
def test_broken_rule_is_named(question: str, answer: str, rule: Rule):
    assert rule in broken(question, answer, facts_of(question))


# Found in a review. Every one of them was accepted before.
IN_NOVEMBER = "In November ({p1}) your average glucose was {p1_mean}"
FALSE = [
    # Whether a value is in the range is no fact.
    (MEAN_EN, f"{IN_NOVEMBER}, above the target range."),
    (MEAN_EN, f"{IN_NOVEMBER}, within the target range."),
    (
        GENERAL_EN,
        "Last week ({p1}) your average glucose was {p1_mean}, above {limits}. The"
        " minimum was {p1_minimum} and the maximum was {p1_maximum}. Your time in the"
        " target range was {p1_in_range_percentage}, with {p1_below_range_percentage}"
        " below the range and {p1_above_range_percentage} above.",
    ),
    (MEAN_RU, "В ноябре ({p1}) средний был {p1_mean}, что выше целевого диапазона."),
    (
        EXTREMES_EN,
        "This month ({p1}) your lowest glucose was {p1_minimum}, below the target"
        " range, and your highest was {p1_maximum}.",
    ),
    (
        IN_EN,
        "In November ({p1}) your glucose was between {limits}. The time in the target"
        " range was {p1_in_range_percentage}.",
    ),
    (
        ABOVE_HOURS_EN,
        "In November ({p1}), on average, you were above the target range ({limits}) for"
        " {p1_above_range_duration}.",
    ),
    # A direction in the model's own words.
    (
        COMPARED_EN,
        "Your highest average was last week ({p2}): {p2_mean}. In November ({p1}) the"
        " average was {p1_mean}. That is {p1_mean_than_p2} than last week.",
    ),
    (
        COMPARED_RU,
        "Самый высокий средний уровень был на прошлой неделе ({p2}): {p2_mean}. В"
        " ноябре ({p1}) средний уровень был {p1_mean}. Это {p1_mean_than_p2}, чем на"
        " прошлой неделе.",
    ),
    # A difference or a value of the other period.
    (
        COMPARED_EN,
        f"{IN_NOVEMBER}, compared to last week ({{p2}}), when it was"
        " {p1_mean_than_p2}. Last week the average was {p2_mean}.",
    ),
    (
        COMPARED_RU,
        "В ноябре ({p1}) средний был {p1_mean} по сравнению с прошлой неделей ({p2}),"
        " когда он был {p1_mean_than_p2}. На прошлой неделе средний был {p2_mean}.",
    ),
    *(
        (
            COMPARED_EN,
            f"Last week ({{p2}}), {words} November ({{p1}}), the average was"
            " {p1_mean}. Last week the average was {p2_mean}. In November it was"
            " {p1_mean_than_p2} than last week.",
        )
        for words in ("compared with", "as in", "and in", "unlike in")
    ),
    (
        COMPARED_RU,
        "На прошлой неделе ({p2}), как и в ноябре ({p1}), средний был {p1_mean}. На"
        " прошлой неделе средний был {p2_mean}. В ноябре он был {p1_mean_than_p2}, чем"
        " на прошлой неделе.",
    ),
    # Another name for a value of the same kind.
    (
        COMPARED_EN,
        f"{IN_NOVEMBER}. That is {{p1_mean_than_p2}} than last week ({{p2}}). Last week"
        " the peak was {p2_mean}.",
    ),
    (
        IN_COMPARED_EN,
        "In November ({p1}) you were in the target range ({limits}) for"
        " {p1_in_range_percentage} of the time. That is {p1_in_range_than_p2} than last"
        " week ({p2}), when you were outside the range for {p2_in_range_percentage}."
        " Last week's data covers only {p2_coverage} of the period.",
    ),
    (COUNT_EN, "In November ({p1}) you had {p1_measurement_count} outside the range."),
    # A part of a period, or what is around it.
    *(
        (MEAN_EN, f"{words} November ({{p1}}) your average was {{p1_mean}}.")
        for words in (
            *("Before", "After", "In early", "At the end of", "Except in", "Until"),
            *("On the first of", "On the seventh of", "On the sixteenth of"),
        )
    ),
    *(
        (MEAN_RU, f"{words} ноября ({{p1}}) средний был {{p1_mean}}.")
        for words in ("До", "После", "В начале", "В конце", "Пятого", "Седьмого")
    ),
    # An addition without a value, whatever its words are.
    (MEAN_EN, f"{IN_NOVEMBER}, comfortably inside the target."),
    (MEAN_EN, f"{IN_NOVEMBER}, a sign of illness."),
    (MEAN_EN, f"{IN_NOVEMBER} under a lot of pressure."),
    (MEAN_EN, "Under pressure, your average in November ({p1}) was {p1_mean}."),
    (MEAN_RU, "В ноябре ({p1}) средний был {p1_mean}, видна усталость."),
    (MEAN_RU, "В ноябре ({p1}), на фоне усталости, средний был {p1_mean}."),
    (MEAN_EN, f"{IN_NOVEMBER} in several cases."),
    (MEAN_EN, f"{IN_NOVEMBER}, a couple."),
    (MEAN_EN, f"{IN_NOVEMBER} at lunchtime."),
    # A share of the period.
    *(
        (
            IN_EN,
            f"In November ({{p1}}) you were in the target range ({{limits}}) for"
            f" {{p1_in_range_percentage}} of the {words} period.",
        )
        for words in ("total", "selected", "whole")
    ),
    (
        IN_RU,
        "В ноябре ({p1}) вы были в целевом диапазоне ({limits})"
        " {p1_in_range_percentage} от всего периода.",
    ),
    (
        "What percentage of the time was I in range in the last 7 days?",
        "You were in the target range ({limits}) for {p1_in_range_percentage} of {p1}."
        " The data covers only {p1_coverage}.",
    ),
    # What is not in the data.
    (
        IN_COMPARED_EN,
        "In November ({p1}) you were in the target range ({limits}) for"
        " {p1_in_range_percentage} of the time. That is {p1_in_range_than_p2} than last"
        " week ({p2}), when it was {p2_in_range_percentage}. Last week the data fails"
        " to cover {p2_coverage} of the period.",
    ),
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
        (MEAN_RU, f"В ноябре ({{p1}}) средний был {{p1_mean}}, {words}.")
        for words in (
            *("это преддиабет", "это неплохо", "за счёт спорта", "в результате диеты"),
            *("на фоне простуды", "в связи с болезнью", "данных недостаточно"),
        )
    ),
    # Another language in the same letters.
    (COUNT_EN, "Im November ({p1}) haben Sie {p1_measurement_count}."),
    (MEAN_EN, "En November ({p1}) votre average est {p1_mean}."),
]


@pytest.mark.parametrize(("question", "answer"), FALSE)
def test_false_answer_is_rejected(question: str, answer: str):
    assert broken(question, answer, facts_of(question))


TOO_FEW = (glucose(count=2), glucose())


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            MEAN_EN,
            "In November ({p1}) your average could not be calculated because there were"
            " too few measurements ({p1_too_few}).",
        ),
        (MEAN_EN, "In November ({p1}) there is not enough data ({p1_too_few})."),
        (
            MEAN_RU,
            "В ноябре ({p1}) данных недостаточно для расчёта среднего, так как было"
            " слишком мало измерений ({p1_too_few}).",
        ),
    ],
)
def test_too_few_measurements_are_the_only_reason(question: str, answer: str):
    facts = facts_of(question, statistics=TOO_FEW)
    assert messages(question, answer, facts) == {}

    for word in ("because there were", "так как было"):
        invented = answer.replace(f"{word} too", "because of stress, too")
        invented = invented.replace(f"{word} слишком", "из-за стресса слишком")
        if invented != answer:
            assert Rule.CLAIMS in broken(question, invented, facts)


@pytest.mark.parametrize(
    "answer",
    ["{p1_*mean*}", "{`p1_mean`}", "{p1_mean`}", "{ p1_mean}"],
)
def test_malformed_reference_is_not_repaired(answer: str):
    text = f"In November ({{p1}}) your average was {answer}."

    assert Rule.REFERENCES in broken(MEAN_EN, text, facts_of(MEAN_EN))


def test_formatting_is_left_out():
    text = cleaned(MEAN_EN, "## In November\n**Average**: `{p1_mean}`  ", {})

    assert text == "In November\nAverage: {p1_mean}"


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (GENERAL_EN, "{p1_in_range_percentage}% and", "{p1_in_range_percentage} and"),
        (GENERAL_EN, "It was {p1_mean} mmol/L.", "It was {p1_mean}."),
        (COUNT_RU, "{p1_measurement_count} измерения.", "{p1_measurement_count}."),
        # Another unit than that of the value.
        (GENERAL_EN, "{p1_mean}%", None),
        (GENERAL_EN, "{p1_mean} measurements", None),
        (GENERAL_EN, "{p1_below_range_percentage} mmol/L", None),
        (GENERAL_EN, "{p2_mean}%", None),
        (COUNT_EN, "{p1_measurement_count} mmol/L", None),
        (COUNT_EN, "{p1_measurement_count}%", None),
    ],
)
def test_only_a_unit_that_the_value_has_already_is_left_out(
    question: str, answer: str, expected: str | None
):
    assert cleaned(question, answer, facts_of(question)) == (expected or answer)


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (OUTSIDE_RU, "За последние 7 дней ({p1}) вы", "За {p1} вы"),
        (OUTSIDE_EN, "In the last 7 days ({p1}), you", "In {p1}, you"),
        (OUTSIDE_EN, "It was so in the last seven days ({p1}).", "It was so in {p1}."),
        (DATES_RU, "С 5 по 12 ноября ({p1}) средний", "За {p1} средний"),
        (DATES_EN, "The average from 5 to 12 November ({p1})", "The average for {p1}"),
        ("My average in 2025", "In 2025 ({p1}) the", "For {p1} the"),
        # Another preposition, which would then stand before the dates.
        (DATES_RU, "До 5 ноября ({p1}) средний", None),
        ("My average on 5 November", "Before 5 November ({p1}) the", None),
        ("Time in range on 5 November", "Half of 5 November ({p1})", None),
        # Another period, no reference, or a name without a number.
        (OUTSIDE_RU, "За последние 8 дней ({p1}) вы", None),
        (OUTSIDE_EN, "In the last 7 weeks ({p1}), you", None),
        (DATES_RU, "С 5 по 13 ноября ({p1}) средний", None),
        (OUTSIDE_EN, "In the last 7 days you", None),
        (MEAN_EN, "In November ({p1}) your", None),
    ],
)
def test_only_the_own_name_of_a_period_is_left_out(
    question: str, answer: str, expected: str | None
):
    assert cleaned(question, answer, facts_of(question)) == (expected or answer)


def test_month_in_two_years_is_told_apart_only_by_the_reference():
    question = "Compare my average in November 2025 and November 2026"
    facts = facts_of(question)
    good = (
        "In November ({p1}) your average was {p1_mean}. That is {p1_mean_than_p2} than"
        " in November ({p2}), when it was {p2_mean}."
    )

    assert messages(question, good, facts) == {}
    assert Rule.PERIODS in broken(
        question,
        good.replace("({p2}), when it was {p2_mean}", "when it was {p2_mean}, ({p2})"),
        facts,
    )


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (MEAN_EN, "{" * 20_000),
        (MEAN_EN, "in the " * 10_000),
        (COMPARED_EN, "In November ({p1}) average {p1_mean} than " * 400),
        (GENERAL_RU, "время в целевом диапазоне " * 2_000),
        (MEAN_EN, "it was the " * 5_000 + "peak {p1_mean}"),
        (MEAN_EN, "{p1_mean}, and " * 1_000),
        (MEAN_EN, "The average was {p1_mean}. " * 1_000),
    ],
    ids=[
        *("braces", "words", "references", "labels"),
        *("known words", "clauses", "sentences"),
    ],
)
def test_answer_of_a_model_that_repeats_itself_is_checked_quickly(
    question: str, answer: str
):
    assert broken(question, answer, facts_of(question))


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        (
            IN_COMPARED_RU,
            "Время в диапазоне в ноябре ({p1_in_range_than_p2}), чем на прошлой неделе",
            '"было {p1_in_range_than_p2}"',
        ),
        (MEAN_EN, "Your average in November ({p1_mean})", '"was {p1_mean}"'),
        (OUTSIDE_EN, "In the last 7 days you", 'Call the period p1 only "for {p1}"'),
        (GENERAL_EN, "Last week ({p1})", "{p1_mean}"),
    ],
)
def test_model_is_told_what_to_write_instead(question: str, answer: str, expected: str):
    found = messages(question, answer, facts_of(question))

    assert any(expected in message for told in found.values() for message in told)
