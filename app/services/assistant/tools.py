"""The tools the model may request, and the result that the client gets."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.llm.provider import ToolDefinition, ToolRequest
from app.services.assistant.filters import (
    asks_for_a_number_of_measurements,
    asks_for_another_number,
)
from app.services.assistant.periods import Interval, MonthDay, Period
from app.services.assistant.text import fold
from app.services.assistant.vocabulary import DOUBTFUL_WORDS

# Fewer would reveal single values. It lowers that risk but does not remove it.
MIN_MEASUREMENTS = 4
# Percent of the period. With less Coverage the answer has to mention it.
LOW_COVERAGE = 70


class Metric(StrEnum):
    AVERAGE = "average"
    MEASUREMENT_COUNT = "measurement_count"


class DeclineReason(StrEnum):
    OTHER_CALCULATION = "other_calculation"
    SEVERAL_QUESTIONS = "several_questions"
    PART_OF_THE_TIME = "part_of_the_time"
    UNCLEAR_PERIOD = "unclear_period"
    MEDICAL = "medical"
    OFF_TOPIC = "off_topic"


# The model chose the average for 15 of 18 questions such as "How was my sugar?" while
# it was the only metric. With this one to choose it says what it understood, and the
# question is declined.
NOT_NAMED = "not_named"

# The names were chosen in trials with the real model: it tells "last week" from "the
# last week" by them more than by their meanings, and wrote last_year without having it.
_KINDS = {
    "all_data": "the question has no word about time. This is a clear period",
    "past_hours": "the last n hours. «за сутки» is n 24",
    "past_days": "the last n days, «за 10 дней»",
    "past_weeks": "the last n weeks back from now. n 1: «за неделю», «за последнюю"
    " неделю», the last week, the past week",
    "past_months": "the last n months back from now. n 1: «за месяц», the last month,"
    " the past month; n 6: «за полгода»",
    "past_years": "the last n years back from now. n 1: «за год», «за последний год»,"
    " the last year, the past year",
    "today": "today, «сегодня», «за день»",
    "yesterday": "yesterday, «вчера»",
    "night": "one night: «ночью», «за ночь», «прошлой ночью», last night. With end if"
    " it has a date: the day on which the night ends. «в ночь с 5 на 6 ноября» is night"
    " with end 11-06, never dates; «ночью 5 ноября» is night with end 11-05",
    "last_week": "the calendar week before this one: «на прошлой неделе», «за прошлую"
    " неделю», last week. Not the last week",
    "last_month": "the calendar month before this one: «в прошлом месяце», last month."
    " Not the last month",
    "last_year": "the calendar year before this one: «в прошлом году», last year. Not"
    " the last year",
    "this_week": "this week, «на этой неделе», «с начала недели»",
    "this_month": "this month, «в этом месяце», «с начала месяца», since the start of"
    " the month",
    "this_year": "this year, «в этом году», «с начала года»",
    "month": "a month by its name, with month",
    "year": "a year by its number, such as 2025, with year",
    "dates": "one day or a range of days by their dates, with start and end",
}

_PERIOD_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "description": (
        "The period exactly as the question names it. «за» with a unit alone («за"
        " неделю», «за месяц», «за год»), and the last or the past with the, are"
        " counted back from now: past_weeks, past_months or past_years. They are never"
        " a calendar week, month or year. kind is one of these. "
        + " ".join(f"{kind}: {meaning}." for kind, meaning in _KINDS.items())
    ),
    "properties": {
        "kind": {"type": "string", "enum": list(_KINDS)},
        "n": {"type": "integer", "description": "How many, only for past_*."},
        "month": {"type": "integer", "description": "1 to 12, only for month."},
        "year": {
            "type": "integer",
            "description": "Only if the question names a year. Never guess it.",
        },
        "start": {"type": "string", "description": "The first day as MM-DD."},
        "end": {
            "type": "string",
            "description": "The last day as MM-DD, the same for one day.",
        },
    },
    "required": ["kind"],
}

ANALYZE_TOOL = ToolDefinition(
    name="analyze_period",
    description=(
        "Calculate one value of one period: the average glucose, or how many glucose"
        " measurements there are. Call it only if the question itself asks for one of"
        " these two, and for nothing else. Glucose or sugar alone, without a word such"
        " as average, mean, usually or typical, is no question about the average."
    ),
    parameters={
        "type": "object",
        "properties": {
            "metric": {
                "type": "string",
                "enum": [*(metric.value for metric in Metric), NOT_NAMED],
                "description": (
                    "average: the question has a word for it, such as average, mean,"
                    " usually, typical, средний, средняя, в среднем or обычно. So"
                    " «средний сахар» and mean glucose are average."
                    " measurement_count: how many measurements, readings or tests"
                    " there are in the period, all of them, such as «сколько"
                    " измерений» or how many times I tested. not_named: it has no word"
                    " for either and asks how glucose was, how it went or just for"
                    " glucose."
                ),
            },
            "metric_words": {
                "type": "string",
                "description": (
                    "The words of the question that ask for this metric, copied"
                    " exactly in its language, such as «средний», «обычно», average,"
                    " «сколько измерений» or how many readings, with what is counted."
                    " Empty only if metric is not_named: glucose, sugar and how are no"
                    " such words."
                ),
            },
            "period": _PERIOD_PARAMETERS,
        },
        "required": ["metric", "metric_words", "period"],
        "additionalProperties": False,
    },
)

DECLINE_TOOL = ToolDefinition(
    name="decline",
    description=(
        "Call this if neither the average nor the number of all measurements of one"
        " period is exactly what is asked. The backend then words the refusal."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "enum": [reason.value for reason in DeclineReason],
                "description": (
                    "other_calculation: anything else, such as a minimum, a maximum or"
                    " peak, how high or low it went, how many measurements were high,"
                    " low or in range, how often or how many per day, on how many"
                    " days, time in, below or above the target range, a comparison, a"
                    " change, a moment or which period has data. Also a question about"
                    " glucose that names no value: how it was, what it was, show it."
                    " several_questions: more than one value, such as the average and"
                    " the number of measurements."
                    " part_of_the_time: only some of the time in a period, such as"
                    " every night, mornings, weekends, meals or an activity."
                    " unclear_period: the question names a period, but it is not"
                    " exact, has no beginning or end, is only a part of another one,"
                    " leaves something out or is an event. Not if it names none: that"
                    " is all_data."
                    " medical: whether a value is good, a cause, a diagnosis or"
                    " treatment."
                    " off_topic: not about this data."
                ),
            }
        },
        "required": ["reason"],
        "additionalProperties": False,
    },
)

TOOL_DEFINITIONS = (ANALYZE_TOOL, DECLINE_TOOL)


@dataclass(frozen=True)
class Analysis:
    """What the model chose to calculate."""

    metric: Metric
    # None if its arguments name no period, such as a month without its number.
    period: Period | None


@dataclass(frozen=True)
class ToolCall:
    """A tool that ran, with the arguments that were actually used."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class RequestError(ValueError):
    """Explains to the model what is wrong with its requests."""


class NotShownError(RequestError):
    """It quotes no words that ask for the metric. There may be none."""


# With these words in the question it asks for something else, whatever was chosen.
_CONTRADICTS: Mapping[Metric, Callable[[str], bool]] = {
    Metric.AVERAGE: asks_for_a_number_of_measurements,
    Metric.MEASUREMENT_COUNT: asks_for_another_number,
}

# What a question about glucose has without asking for any value of it.
_NAMES_NO_VALUE = re.compile(
    r"(?<!\w)(?:glucose|sugars?|blood|levels?|numbers?|data|how|what|which|s|is|was|are"
    r"|were|did|do|does|the|a|an|i|me|my|of|in|on|for|about|at|to|like|show|tell|give"
    r"|check"
    r"|глюкоз\w*|сахар\w*|кров\w*|уров\w+|показател\w+|данны\w+|значени\w+|как\w*|что"
    r"|сколько|был\w*|есть|у|меня|мне|мо[йяеи]|моя|моей|мою|моего|и|в|на|за|по|с|со|о"
    r"|про|покажи\w*|скажи\w*|расскажи\w*|дай\w*)(?!\w)"
)
# But «сколько сахар» asks for glucose, and «сколько данных» for their number.
_COUNTS = re.compile(
    r"(?<!\w)(?:сколько|число|количество) .*(?:данных|значений|показателей)(?!\w)"
    r"|(?<!\w)number .*data(?!\w)"
)


# Only the arguments that belong to the kind are read. A needless one cannot do harm,
# because the period is compared with that of the question.
class _PeriodArguments(BaseModel):
    kind: str
    n: int | None = None
    month: int | None = None
    year: int | None = None
    start: MonthDay | None = None
    end: MonthDay | None = None


class _AnalysisArguments(BaseModel):
    metric: str
    metric_words: str = ""
    period: dict[str, Any] = Field(default_factory=dict)


_PERIOD: TypeAdapter[Period] = TypeAdapter(Period)


def read_choice(
    requests: Sequence[ToolRequest], question: str
) -> Analysis | DeclineReason:
    """Return what the model chose, or raise RequestError if it is no choice."""
    for request in requests:
        if request.name == DECLINE_TOOL.name:
            # Whatever else it requested: it has understood that this is not enough.
            return _read_reason(request.arguments)

    request = requests[0]
    if any(other != request for other in requests):
        raise RequestError(
            "Call exactly one tool, once. If the question asks for more than one"
            " value, call decline."
        )
    if request.name != ANALYZE_TOOL.name:
        names = " and ".join(tool.name for tool in TOOL_DEFINITIONS)
        raise RequestError(f"Unknown tool. There are only {names}.")

    try:
        arguments = _AnalysisArguments.model_validate(request.arguments)
    except ValidationError:
        raise RequestError(
            "Invalid arguments. analyze_period needs metric and period."
        ) from None
    try:
        metric = Metric(arguments.metric)
    except ValueError:
        # It understood that something else is asked for.
        return DeclineReason.OTHER_CALCULATION
    words = arguments.metric_words
    if _CONTRADICTS[metric](question) or not _is_in(words, question):
        return DeclineReason.OTHER_CALCULATION
    is_shown = _names_a_value(words, metric)
    # «Сколько» without what is counted can be corrected, "sugar" for the average not.
    if not is_shown and (not words.strip() or metric is Metric.MEASUREMENT_COUNT):
        raise NotShownError(
            "metric_words do not show what is asked for. If the question has words that"
            " ask for this metric, call analyze_period again and copy them, with what"
            " is counted if they ask for a number. Otherwise call decline."
        )
    if not is_shown:
        return DeclineReason.OTHER_CALCULATION

    return Analysis(metric, _read_period(arguments.period))


def _is_in(words: str, question: str) -> bool:
    asked = _split(question)
    return all(
        any(_is_same_word(word, other) for other in asked) for word in _split(words)
    )


def _names_a_value(words: str, metric: Metric) -> bool:
    """Tell whether these are not only words for glucose.

    What they mean is left to the model. But it chose the average for "How is my
    sugar?" at times, and then there is nothing in the question that it can show.
    """
    quoted = " ".join(_split(words))
    if metric is Metric.MEASUREMENT_COUNT and _COUNTS.search(quoted):
        return True
    # "Sugar for the year" neither.
    others = DOUBTFUL_WORDS.sub("", _NAMES_NO_VALUE.sub("", quoted))
    return re.search(r"[^\W\d]", others) is not None


def _split(text: str) -> list[str]:
    return re.findall(r"\w+", fold(text).lower())


def _is_same_word(quoted: str, asked: str) -> bool:
    """The model quoted "средняя" for "среднюю". Short words have to be the same."""
    return quoted == asked or (len(quoted) > 5 and asked.startswith(quoted[:-2]))


def _read_reason(arguments: dict[str, Any]) -> DeclineReason:
    try:
        return DeclineReason(arguments.get("reason", ""))
    except ValueError:
        return DeclineReason.OTHER_CALCULATION


def _read_period(arguments: dict[str, Any]) -> Period | None:
    given = {name: value for name, value in arguments.items() if value not in ("", 0)}
    try:
        period = _PeriodArguments.model_validate(given)
        return _PERIOD.validate_python(
            {"kind": period.kind, **_choose_arguments(period)}
        )
    except ValidationError:
        return None


def _choose_arguments(period: _PeriodArguments) -> dict[str, Any]:
    match period.kind:
        # "A month" and "a year" without saying which: «за год». The bounds still have
        # to be those that the backend read.
        case "month" if period.month is None:
            return {"kind": "past_months", "n": 1}
        case "year" if period.year is None:
            return {"kind": "past_months", "n": 12}
        case "past_hours" | "past_days" | "past_weeks" | "past_months":
            return {"n": period.n}
        case "past_years":
            return {"kind": "past_months", "n": 12 * (period.n or 0)}
        case "month":
            return {"month": period.month, "year": period.year}
        case "year":
            return {"year": period.year}
        case "dates":
            start, end, year = period.start, period.end, period.year
            # "From 28 December to 3 January 2026" has the year of its end.
            if year is not None and start and end and end < start:
                year -= 1
            return {"start": start, "end": end, "year": year}
        case "night":
            return {"day": period.end or period.start, "year": period.year}
        case _:
            return {}


def describe_arguments(
    metric: Metric, period: Period, interval: Interval | None, timezone: ZoneInfo
) -> dict[str, Any]:
    """Give the period as the question names it, and the computed bounds."""
    return {
        "metric": metric.value,
        "period": period.model_dump(exclude_none=True),
        **_describe_bounds(interval, timezone),
    }


def describe_count(
    *, interval: Interval | None, count: int, timezone: ZoneInfo
) -> dict[str, Any]:
    """Give the number of measurements with its period. Zero is an answer as well."""
    return {
        **_describe_bounds(interval, timezone),
        **_describe_days(interval, timezone),
        "timezone": timezone.key,
        "measurement_count": count,
    }


def describe_average(
    *,
    interval: Interval | None,
    average: Decimal | None,
    count: int,
    coverage: Decimal | None,
    timezone: ZoneInfo,
) -> dict[str, Any]:
    """Give the average with its period, or without it if there is too little data."""
    result = describe_count(interval=interval, count=count, timezone=timezone)
    if count < MIN_MEASUREMENTS or average is None or coverage is None:
        return {**result, "insufficient_data": True}

    return {
        **result,
        "average": _round(average),
        "coverage_percentage": _round(coverage),
        "low_coverage": coverage < LOW_COVERAGE,
    }


def _describe_bounds(
    interval: Interval | None, timezone: ZoneInfo
) -> dict[str, str | None]:
    if interval is None:
        return {"start": None, "end": None}
    return {
        "start": _to_timezone(interval.start, timezone).isoformat(),
        "end": _to_timezone(interval.end, timezone).isoformat(),
    }


def _describe_days(
    interval: Interval | None, timezone: ZoneInfo
) -> dict[str, str | None]:
    """Give the first and the last day of the period, both included."""
    if interval is None:
        return {"first_day": None, "last_day": None}

    # The period is empty at the very moment it begins.
    last_moment = max(interval.start, interval.end - timedelta.resolution)
    return {
        "first_day": _to_timezone(interval.start, timezone).date().isoformat(),
        "last_day": _to_timezone(last_moment, timezone).date().isoformat(),
    }


def _round(value: Decimal) -> float:
    """Round to one decimal, as in the answer."""
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _to_timezone(moment: datetime, timezone: ZoneInfo) -> datetime:
    try:
        return moment.astimezone(timezone)
    except OverflowError:
        # Outside the years 1 to 9999 in this time zone.
        return moment.astimezone(UTC)
