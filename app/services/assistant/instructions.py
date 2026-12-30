"""What the model is told: how to choose the values and how to write about them.

Instructions to a model, not a guarantee: the backend must not rely on them.
"""

from collections.abc import Sequence

from app.services.assistant.facts import is_named_by_reference, name_by_reference
from app.services.assistant.periods import Period
from app.services.assistant.tools import STATISTICS_TOOL, TIME_IN_RANGE_TOOL
from app.services.assistant.values import (
    QuestionValues,
    RangePart,
    RangeUnit,
    Statistic,
)

_SUMMARY_UNIT = RangeUnit.PERCENTAGE

INSTRUCTIONS = """\
You answer questions about one dataset of glucose measurements. You decide what to \
calculate and explain the results. The backend calculates everything and puts the \
values into your answer.

First, choose the values:

- If a question is about only some of the time in a period, such as nights, clock \
times, weekends, Mondays or an activity, call report_unsupported_filter and no other \
tool. Never ask for the whole period instead. Whole days, weeks, months, years, dates \
and the last hours, days, weeks or months are whole periods. Limits after above, \
below or between are glucose values and not clock times.
- Otherwise request with the tools exactly what the words of the question ask for: \
nothing else, and nothing left out. If two tools are needed, request both in one step.
- The periods and the limits of the target range are already taken from the question. \
You cannot name others.

Then, explain the results. You get them as facts, each with a reference such as \
{p1_mean} and its meaning. You do not see the values. Write the reference where the \
value belongs, and the backend puts the value with its unit there.

- Write one to six short, natural sentences in plain text. Use every reference that \
you were given, exactly as it is written.
- Say directly before each reference what the value is, such as the average or the \
time in the target range. If the question names a limit of its own, call it the target \
range as well, such as: the time above the target range ({limits}).
- If you were given a reference for how much the data covers, add a sentence with it.
- Write the dates of a period once, in round brackets directly after its name, such \
as: in November ({p1}). Only these dates and the limits go into brackets, no other \
reference. If a fact tells you to write its reference instead of the name, do so.
- If there are two or more periods, name the period before its values, in each \
sentence. Finish one period before you begin the next.
- Never write a number, a unit, a date or an amount yourself, neither in digits nor in \
words, also not in the name of a period.
- Never compare in your own words, such as higher, lower, more, less, increased or \
difference, and do not answer with yes or no. Only a reference with than or same in \
its name compares, and it has the amount and the direction already.
- A percentage in, below or above the target range is one of the time that has data. \
Never call it a percentage of the period.
- Say nothing that is no fact: no reason, guess, judgement, diagnosis or advice, and \
no sentence without a reference."""

_RUSSIAN_EXAMPLE = (
    "В октябре ({p1}) средний уровень глюкозы составил {p1_mean}. Это"
    " {p1_mean_than_p2}, чем вчера ({p2}): вчера средний уровень был {p2_mean}. Время"
    " в целевом диапазоне ({limits}) вчера составило {p2_in_range_percentage}. Данные"
    " за вчера охватывают только {p2_coverage} периода."
)
_ENGLISH_EXAMPLE = (
    "In October ({p1}) your average glucose was {p1_mean}. That is {p1_mean_than_p2}"
    " than yesterday ({p2}): yesterday the average was {p2_mean}. Yesterday the time in"
    " the target range ({limits}) was {p2_in_range_percentage}. Yesterday the data"
    " covers only {p2_coverage} of the period."
)


def build_instructions(
    *, asked: QuestionValues, periods: Sequence[Period], russian: bool
) -> str:
    # The model repeated "the last 7 days" from the question, which has a number.
    names = "".join(
        f"Name of a period: call p{number} only"
        f' "{name_by_reference(number, russian=russian)}" and never as the question'
        " does, because that has a number.\n"
        for number, period in enumerate(periods, start=1)
        if is_named_by_reference(period)
    )
    return (
        f"{INSTRUCTIONS}\n\n"
        "Example of an answer to another question:"
        f" {_RUSSIAN_EXAMPLE if russian else _ENGLISH_EXAMPLE}\n"
        f"Values of the question: {_describe_values(asked)}\n"
        f"{names}"
        # Without this the model answered some English questions in Russian or French.
        "Language of the question and of the answer:"
        f" {'Russian' if russian else 'English'}"
    )


def _describe_values(asked: QuestionValues) -> str:
    """Tell the summary, but leave the choice to the model if the question names it."""
    if asked.general:
        statistics = [value for value in Statistic if value in asked.values.statistics]
        time_in_range = asked.values.time_in_range
        # As requests: from a list of values the model mixed up the two tools.
        parts = [part for part in RangePart if (part, _SUMMARY_UNIT) in time_in_range]
        return (
            "it names no value. Request exactly this summary, both in one step:"
            f" {STATISTICS_TOOL.name} with values {', '.join(statistics)};"
            f" {TIME_IN_RANGE_TOOL.name} with parts {', '.join(parts)} and units"
            f" {_SUMMARY_UNIT}."
        )
    if asked.without_unit:
        return (
            "it names what it asks for, but no unit for the time: use percentage alone."
        )
    return "it names what it asks for."


def build_request_for_tools() -> str:
    """Ask for tools, because the answer was written without having run one."""
    return (
        "You answered without a result, so nothing of this can be used. Request with"
        " the tools exactly what the question asks for, and answer it only after you"
        " have the results. Do not mention this correction."
    )


def build_correction(messages: Sequence[str]) -> str:
    """Ask for the answer again, because it breaks a rule."""
    reasons = "\n".join(f"- {message}." for message in messages)
    return (
        f"This answer cannot be used:\n{reasons}\nWrite the whole answer to the"
        " question again and correct this. Keep every reference that was right. Do not"
        " mention this correction."
    )
