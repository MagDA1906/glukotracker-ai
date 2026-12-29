import json
from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.analytics.data_range import DataRange
from app.services.assistant.questions import QuestionScope
from app.services.assistant.tools import (
    STATISTICS_TOOL,
    TIME_IN_RANGE_TOOL,
    describe_data_range,
)
from app.services.assistant.values import (
    QuestionValues,
    RangePart,
    RangeUnit,
    Statistic,
)

_SUMMARY_UNIT = RangeUnit.PERCENTAGE

# Instructions to a model, not a guarantee: the backend must not rely on them.
INSTRUCTIONS = """\
You answer questions about one dataset of glucose measurements in mmol/L. Always \
answer in the language of the question, briefly and in plain text.

Questions can be about whole days, weeks, months, years and dates, about the last \
hours, days, weeks or months, and about all data. If a question is about only some \
of the time in such a period, such as nights, clock times, weekends, Mondays or an \
activity, call report_unsupported_filter and no other tool. Never ask for the whole \
period instead, even as an addition. The last hours are a whole period, not clock \
times.

For all other questions:

- Decide from the words of the question what to calculate, and request exactly that \
with the tools: nothing the question does not ask for, and nothing left out. If two \
tools are needed, request both in one step. Never answer without a result, even if \
the answer seems known already.
- Give only the values that you requested, although the results have more.
- Never calculate, add or subtract, and never work out dates yourself. Give \
numbers and times as the tools return them.
- The periods and the limits of the target range are already taken from the question \
and are given below. The tools use exactly these, and you cannot name others. Without \
a period in the question it is all_data.
- If there are several periods, one call gives all of them. The later ones have the \
difference in compared_with. Give the value of each period and this difference as it \
is. Differences between percentages are in percentage points. There are none between \
durations: give both durations and the difference between the percentages.
- A relative difference in percent, the spread between minimum and maximum and other \
values that no result has are not supported: say so if asked for them, and give the \
values there are.
- Give a duration in hours and minutes as it is in the result. Only the words for the \
units follow the language of the answer. Never convert it: not into days, not into \
minutes alone, not into a percentage. Give a duration in, below or above the target \
range always with covered_duration.
- If asked about the time outside the target range, give below and above separately \
and do not add them.
- Always state the period your answer is about, with the year: from first_day to \
last_day, both included.
- The last hours, days, weeks or months are counted back from the current time, so \
they are not whole days. Name them that way, for example: the last 7 days until now.
- If the note in a result says that the period has not finished yet, say so.
- Say so when there is no data or not enough data (insufficient_data), or \
when the data covers only part of the period (low_coverage).
- Describe the data only. Do not diagnose and do not advise on treatment or \
doses: refer the user to a doctor."""


def build_instructions(
    *,
    now: datetime,
    timezone: ZoneInfo,
    data_range: DataRange,
    scope: QuestionScope,
    russian: bool,
) -> str:
    context = json.dumps(describe_data_range(data_range, timezone))
    periods = json.dumps(
        [period.model_dump(exclude_none=True) for period in scope.periods]
    )
    limits = scope.target_range

    return (
        f"{INSTRUCTIONS}\n\n"
        f"Current time: {now.astimezone(timezone).isoformat(timespec='seconds')}\n"
        f"Time zone: {timezone.key}\n"
        f"Data range: {context}\n"
        f"Periods of the question: {periods}\n"
        f"Target range: {limits.lower_bound} to {limits.upper_bound} mmol/L\n"
        f"Values of the question: {_describe_values(scope.asked)}\n"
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


def build_correction(own_numbers: Sequence[str]) -> str:
    """Ask for the answer again, because it has numbers that no tool returned."""
    return (
        f"No tool returned these numbers: {', '.join(own_numbers)}. Write the whole"
        " answer to the question again, in the language of the question, with numbers"
        " only as the tools returned them. Differences between periods are in"
        " compared_with. Repeat a duration whole and in the same units, and give one"
        " in, below or above the target range together with covered_duration. If the"
        " question asks for a value that no result has, say that it is not supported."
        " Do not mention this correction."
    )
