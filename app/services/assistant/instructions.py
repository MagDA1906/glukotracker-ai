import json
from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.analytics.data_range import DataRange
from app.services.assistant.questions import QuestionScope
from app.services.assistant.tools import describe_data_range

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

- Use the tools for every number and for the period the data covers. Call the \
tool even if the answer seems known already.
- Never calculate, add or subtract, and never work out dates yourself. Give \
numbers and times as the tools return them.
- The periods and the limits of the target range are already taken from the question \
and are given below. The tools use exactly these and take no arguments. Without a \
period in the question it is all_data.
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
- If no tool can answer the question, say that it is not supported. Do not guess.
- Describe the data only. Do not diagnose and do not advise on treatment or \
doses: refer the user to a doctor.
- Decline questions that are not about this data."""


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
        # Without this the model answered some English questions in Russian or French.
        "Language of the question and of the answer:"
        f" {'Russian' if russian else 'English'}"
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
