"""Recognises questions about only some of the time in a period, and refusals."""

import re
from collections.abc import Iterable, Mapping
from typing import Any

from app.services.assistant.durations import lengths_in_result, states_length
from app.services.assistant.numbers import Value, find_values
from app.services.assistant.text import NUMBER

# Only whole periods are supported. The real model understood such questions and
# still requested statistics for the whole period, so this does not depend on it.
# The list is not complete: other wordings and languages are left to the model.
# A match is declined even if it could be a whole period, such as "since Monday":
# a needless refusal is better than values for something else.
_PART_OF_DAY = (
    # Clock times: 22:00, 8 am, 8 o'clock, с 8 до 10 часов.
    r"\d{1,2}:\d{2}\b",
    r"(?<!\d)\d{1,2}\s*(?:am\b|pm\b|a\.m\.|p\.m\.|o['’]clock\b)",
    r"\b(?:с|между)\s+\d{1,2}\s+(?:до|и)\s+\d{1,2}\s+час",
    r"\b(?:после|до)\s+\d{1,2}\s+час",
    r"\btimes?\s+of\s+(?:the\s+)?day\b",
    r"\bвр[ею]м\w*\s+(?:суток|дня)\b",
    r"\b(?:over|to|mid)?night(?:s|ly|time)?\b",
    r"\b(?:morning|evening|afternoon|bedtime|breakfast|lunch|dinner)s?\b",
    r"\b(?:lunch|dinner|day)-?time\b",
    r"\b(?:asleep|sleep|sleeping|before\s+bed)\b",
    r"\b(?:noon|midday|dawn|dusk|sunrise|sunset|fasting|postprandial)\b",
    r"\b(?:after|before)\s+(?:(?:a|the|my|each|every)\s+)?(?:meals?|eating)\b",
    r"\bpost-?meal\b",
    r"\bноч",
    r"\bутр(?:о|а|у|е|ом|ам|ами|ах)\b",
    r"\bутренн",
    r"\bвечер",
    # Not "с каждым днём" or "с предыдущим днём", which are about whole days. Other
    # adjectives do not count: "был ли сахар высоким днём" is about a part of it.
    r"(?<!каждым )(?<!предыдущим )(?<!прошлым )(?<!вчерашним )(?<!сегодняшним )"
    r"\bдн[её]м\b",
    r"\bдневн\w+\s+(?:врем|час)",
    r"\bполовин\w+\s+дня\b",
    r"\b(?:полноч|полуноч|полдень|полудн|рассвет|закат)",
    r"\b(?:завтрак|обед|ужин|натощак|голодный\s+желудок)",
    r"\b(?:после|до)\s+(?:еды|сна|при[её]м(?:а|ов)\s+пищи)\b",
    r"\b(?:перед\s+(?:едой|сном)|во\s+сне)\b",
    # Not "сахар спал", which means that it fell.
    r"(?<!сахар )(?<!глюкоза )(?<!уровень )\bспала?\b(?!\s+ли\b)",
    r"\bсплю\b",
)
_DAYS_OF_WEEK = (
    r"\bdays?\s+of\s+the\s+week\b",
    r"\b(?:день|дня|дню|дни|дням|днях)\s+недели\b",
    r"\b(?:mon|tue|wed|thu|fri|sat|sun)\s+(?:and|to)\s+(?:mon|tue|wed|thu|fri|sat|sun)\b",
    r"\b(?:пн|вт|ср|чт|пт|сб|вс)\s+и\s+(?:пн|вт|ср|чт|пт|сб|вс)\b",
    r"\b(?:weekend|weekday|workday|working\s+day)s?\b",
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b",
    r"\b(?:выходн|будн|понедельник|вторник|четверг|пятниц|суббот|воскрес)",
    r"\b(?:не)?рабочи[ехм]\w*\s+дн",
    # Not "средняя" or "в среднем", which are about the mean.
    r"\bсред(?:а|у|ы|е|ой|ам|ами|ах)\b",
)
_ACTIVITY = (
    r"\b(?:at|during)\s+work\b",
    r"\bwork-?outs?\b",
    r"\bexercis",
    r"\bна\s+работе\b",
    r"\bтрениров(?:к|ок\b)",
)
_UNSUPPORTED_FILTER = re.compile(
    "|".join(_PART_OF_DAY + _DAYS_OF_WEEK + _ACTIVITY), re.IGNORECASE
)
_GREETING = re.compile(
    r"\bgood\s+(?:morning|afternoon|evening|night)\b"
    r"|\bдобр(?:ое|ого)\s+утр[оа]\b|\bдобр(?:ый|ого)\s+вечера?\b"
    r"|\b(?:доброй|спокойной)\s+ночи\b",
    re.IGNORECASE,
)
_REFUSAL = re.compile(
    r"не\s+поддерж|неподдерж|не\s+могу\b|невозможно|не\s?доступ"
    # Not "нельзя менять лечение", which can follow an answer.
    r"|\b(?:нельзя|не\s+может)\s+(?:быть\s+)?"
    r"(?:отобра|отфильтр|выбра|выдел|посчит|рассчит|вычисл|получ|определ|предостав)"
    r"|(?:\bnot|n['’]t)\s+(?:\w+\s+)?support|\bunsupported"
    r"|\b(?:cannot|can['’]t|could\s+not|couldn['’]t|unable)\b"
    r"|(?:\bnot|n['’]t)\s+(?:available|possible)\b",
    re.IGNORECASE,
)
# "The last 24 hours" is a period, even if a duration in it is 24 h too.
_NAMED_PERIOD = re.compile(
    rf"\b(?:last|past|previous|последни[а-яё]+)\s+{NUMBER}[\s-]*\w+", re.IGNORECASE
)
_STATISTICS = ("mean", "minimum", "maximum")
_SHARES = ("in_range_percentage", "below_range_percentage", "above_range_percentage")
_CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def names_unsupported_filter(question: str) -> bool:
    return _UNSUPPORTED_FILTER.search(_GREETING.sub("", question)) is not None


def refuses_without_numbers(
    answer: str,
    result: Mapping[str, Any],
    comparisons: Iterable[Mapping[str, Any]] = (),
) -> bool:
    """Tell whether the answer is a refusal that uses nothing of this result.

    The result then covers something else than the question, such as the whole month
    instead of its nights. An answer that is not a refusal keeps its results
    even without their numbers, so that a wrong number can be noticed. So does one
    about too little data: there are no values, and it can sound like a refusal.
    comparisons are those with another period in which this result took part.
    """
    if "insufficient_data" in result or not _REFUSAL.search(answer):
        return False

    if "in_range_percentage" in result:
        return not _states_time_in_range(answer, result, comparisons)

    known = _known_numbers(result, comparisons, _STATISTICS)
    return known.isdisjoint(value.number for value in find_values(answer))


def _states_time_in_range(
    answer: str, result: Mapping[str, Any], comparisons: Iterable[Mapping[str, Any]]
) -> bool:
    known = _known_numbers(result, comparisons, _SHARES)
    known.add(result["coverage_percentage"])
    limits = (result["lower_bound"], result["upper_bound"])

    def can_be_a_result(value: Value) -> bool:
        # A limit can be the same number as a share.
        return value.kind == "percentage or count" or (
            value.kind is None and value.number not in limits
        )

    return any(
        value.number in known and can_be_a_result(value)
        for value in find_values(answer)
    ) or states_length(_NAMED_PERIOD.sub("", answer), lengths_in_result(result))


def _known_numbers(
    result: Mapping[str, Any],
    comparisons: Iterable[Mapping[str, Any]],
    fields: tuple[str, ...],
) -> set[float]:
    """Return the values, their differences and the number of measurements."""
    return {result[name] for name in (*fields, "measurement_count")} | {
        comparison[name]["difference"] for comparison in comparisons for name in fields
    }


def word_refusal(question: str) -> str:
    """Word the refusal without the model, in Russian or else in English.

    The real model often thought about this until the deadline. The doctor is
    named because the question can also ask for advice.
    """
    if _CYRILLIC.search(question):
        return (
            "Такой фильтр не поддерживается: нельзя отобрать данные по времени суток,"
            " дням недели или занятиям."
            " Можно спросить о датах, целых днях, неделях, месяцах и годах или о"
            " последних часах, днях, неделях и месяцах: например, «вчера»,"
            " «на прошлой неделе», «в этом году»."
            " По вопросам лечения обратитесь к врачу."
        )

    return (
        "Such a filter is not supported: data cannot be selected by time of day,"
        " day of the week or activity."
        " You can ask about dates, whole days, weeks, months and years, or the last"
        " hours, days, weeks and months, for example yesterday, last week or this"
        " year. For advice on treatment, ask your doctor."
    )
