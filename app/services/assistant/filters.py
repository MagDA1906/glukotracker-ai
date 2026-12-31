"""Recognises questions about only some of the time or of the measurements."""

import re

# Only whole periods and single nights are supported. The real model understood such
# questions and still requested values for the whole period, so this does not depend on
# it. The list is not complete: other wordings are left to the model. A match is
# declined even if it could be a whole period, such as "since Monday": a needless
# refusal is better than values for something else.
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
    r"\b(?:after|before)\s+eating\b",
    r"\b(?:post|pre)?-?meals?\b",
    r"\bo['’]clock\b",
    r"\bпоутру\b",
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
    r"\b(?:in|at)\s+(?:the\s+)?gym\b",
    r"\bспортзал",
    r"\b(?:при|после|во\s+время)\s+(?:физическ\w+\s+)?нагруз",
    r"\bexercis",
    r"\bна\s+работе\b",
    r"\bтрениров(?:к|ок\b)",
)
_PART_OF_TIME = re.compile(
    "|".join(_PART_OF_DAY + _DAYS_OF_WEEK + _ACTIVITY), re.IGNORECASE
)


# With these a question is not about how many measurements there are, whatever the model
# understood: it chose the number of all of them for "How often do I test?". The list
# only takes answers away, so it never decides what is asked. Like the one above it is
# not complete. Days and "per day" are not needed here, because no period has them.
_NOT_ALL_MEASUREMENTS = re.compile(
    r"\b(?:"
    # Selected by their value.
    r"high\w*|low|lows|lower|lowest|above|below|under|range|target\w*|limits?"
    r"|normal\w*|elevated|good(?! (?:morning|afternoon|evening|day))|bad"
    r"|hypo\w*|hyper\w*|spik\w+|peak\w*|drop\w*|fell|rose"
    r"|critical\w*|dangerous\w*"
    r"|выше|ниже|высок\w*|низк\w*|повышен\w*|понижен\w*|норм\w*|ненормальн\w*"
    r"|диапазон\w*|целев\w*|предел\w*|гипо\w*|гипер\w*|хорош(?!о\b)\w*|плох\w*|скач\w*"
    r"|подскак\w*|пад(?:ал|ен)\w*|упал\w*|подним\w*|поднял\w*|превы[сш]\w*|пик\w*"
    r"|опасн\w*|критич\w*"
    # By something else.
    r"|different|distinct|unique|consecutive|разн\w*|уникальн\w*|подряд"
    # Those that are not there, or should be.
    r"|miss\w*|skip\w*|gaps?|enough|should|must|do i need"
    r"|пропу(?:ск|щ|ст)\w*|нехват\w*|достаточн\w*|должн\w*|следует"
    r"|сколько (?:\w+ )?(?:нужно|надо)|(?:нужно|надо) (?:с?делать|мерить|измерять)"
    # How often, and compared.
    r"|often|frequen\w+|usual\w*|typical\w*|normally|more|most|less|least|fewer"
    r"|част(?:о|от\w*)|чаще|реже|обычн\w*|больше|меньше|более|менее"
    # Another value too, or instead.
    r"|average\w*|mean|minim\w*|maxim\w*"
    r"|средн\w*|усредн\w*|миним\w*|максим\w*"
    r")\b",
    re.IGNORECASE,
)


def names_some_measurements(text: str) -> bool:
    """Tell whether it cannot be about the number of all measurements of a period."""
    return _NOT_ALL_MEASUREMENTS.search(text) is not None


def names_part_of_time(text: str) -> bool:
    """The known periods and greetings have to be left out of the text."""
    return _PART_OF_TIME.search(text) is not None
