"""Recognises questions about a part of the day or about some days of the week."""

import re

# Only whole periods are supported. The real model understood such questions and
# still requested statistics for the whole period, so this does not depend on it.
# The list is not complete: other wordings and languages are left to the model.
# A match is declined even if it could be a whole period, such as "since Monday":
# a needless refusal is better than values for something else.
_PART_OF_DAY = (
    # Clock times: 22:00, 8 am, 8 o'clock, с 8 до 10 часов.
    r"\d{1,2}:\d{2}\b",
    r"\d{1,2}\s*(?:am\b|pm\b|a\.m\.|p\.m\.|o['’]clock\b)",
    r"\bс\s+\d{1,2}\s+до\s+\d{1,2}\s+час",
    r"\b(?:over|to|mid)?night(?:s|ly|time)?\b",
    r"\b(?:morning|evening|afternoon|bedtime|breakfast|lunch|dinner)s?\b",
    r"\b(?:noon|dawn|dusk|sunrise|sunset|fasting|postprandial)\b",
    r"\b(?:after|before)\s+(?:meals?|eating|sleep)\b",
    r"\bноч",
    r"\bутр(?:о|а|у|е|ом|ам|ами|ах)\b",
    r"\bутренн",
    r"\bвечер",
    # Not "с каждым днём", which is about whole days.
    r"(?<!каждым )\bдн[её]м\b",
    r"\bдневн(?:ое|ого)\s+врем",
    r"\bполовин\w+\s+дня\b",
    r"\b(?:полноч|полуноч|полдень|полудн|завтрак|обед|ужин|натощак)",
    r"\b(?:после|до)\s+(?:еды|при[её]ма\s+пищи)\b",
    r"\bперед\s+(?:едой|сном)\b",
)
_DAYS_OF_WEEK = (
    r"\b(?:weekend|weekday|workday)s?\b",
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b",
    r"\b(?:выходн|будн|понедельник|вторник|четверг|пятниц|суббот|воскрес)",
    r"\bрабочи[ехм]\w*\s+дн",
    # Not "средняя" or "в среднем", which are about the mean.
    r"\bсред(?:а|у|ы|е|ой|ам|ами|ах)\b",
)
_UNSUPPORTED_FILTER = re.compile("|".join(_PART_OF_DAY + _DAYS_OF_WEEK), re.IGNORECASE)


_CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def names_unsupported_filter(question: str) -> bool:
    return _UNSUPPORTED_FILTER.search(question) is not None


def decline_filter(question: str) -> str:
    """Word the refusal without the model, in Russian or else in English.

    The real model often thought about this until the deadline. The doctor is
    named because the question can also ask for advice.
    """
    if _CYRILLIC.search(question):
        return (
            "Фильтр по времени суток или дням недели не поддерживается."
            " Можно спросить только о целом периоде: например, о дне, неделе,"
            " месяце или диапазоне дат. По вопросам лечения обратитесь к врачу."
        )

    return (
        "Filters by time of day or day of the week are not supported."
        " You can only ask about a whole period, such as a day, a week, a month"
        " or a range of dates. For advice on treatment, ask your doctor."
    )
