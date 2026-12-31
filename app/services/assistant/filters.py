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


# The two lists below take answers away and never decide what is asked. Like the one
# above they are not complete: other wordings are left to the model.

# It chose the number of all measurements for "How often do I test?". "Per day" and "how
# many days" are not needed here, because the backend asks back about them already.
_ANOTHER_NUMBER = re.compile(
    r"\b(?:"
    # Selected by their value.
    r"high\w*|low|lows|lower|lowest|above|below|limits?|target\w*|threshold\w*|exceed\w*"
    r"|(?<!date )range(?! from)|under (?:the|range|target)|in the red|too (?=\w)"
    r"|over (?:three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)"
    r"|(?:ab)?normal\w*|elevated|bad|good(?! (?:morning|afternoon|evening|night|day)\b)"
    r"|critical\w*|dangerous\w*|hypo\w*|hyper\w*|spik\w+|peak\w*|drop\w*"
    r"|r[io]s(?:e|es|en|ing)|f[ae]ll(?:s|en|ing)?|(?:go\w*|went) (?:up|down)"
    r"|выше|ниже|свыше|высок\w*|низк\w*|(?:по|за)(?:выш|ниж)ен\w*|больш(?:их|ие)"
    r"|(?:не|а)?норм\w*|аномальн\w*|(?:не)?хорош(?!о\b)\w*|плох\w*|отличн\w*|опасн\w*"
    r"|критич\w*|красн\w*|диапазон\w*|целев\w*|предел\w*|порог\w*|гипо\w*|гипер\w*"
    r"|скач\w*|подскак\w*|зашкал\w*|превы[сш]\w*|пик\w*|пад(?:ал|ен)\w*|упал\w*"
    r"|поднял\w*|подним\w*|(?:вы)?рос(?:л[аои])?|сни(?:ж|з)\w*|повы(?:ш|с)ал\w*"
    # By something else, or a share of them.
    r"|different|distinct|unique|consecutive|percent\w*|share|proportion|fraction"
    r"|разн\w*|уникальн\w*|подряд|процент\w*|дол[яюи]"
    # Those that are not there, or should be.
    r"|miss\w*|skip\w*|gaps?|lack\w*|enough|(?:in)?sufficient\w*|should|must|do i need"
    r"|пропу(?:ск|щ|ст)\w*|(?:не)?хват\w*|отсутств\w*|достаточн\w*|мало|много|должн\w*"
    r"|следует|сколько (?:\w+ )?(?:нужно|надо)|(?:нужно|надо) (?:с?делать|мерить)"
    # How often. «За день» is today, but with "I do" it is any day.
    r"|often|frequen\w+|regular\w*|intervals?|usual\w*|typical\w*|normally"
    r"|(?:over|in) an? (?:day|week|month|year)"
    r"|част(?:о|от\w*)|регулярн\w*|периодичност\w*|интервал\w*|обычн\w*"
    r"|(?:делаю|меряю|измеряю|проверяю) (?:\w+ )?за (?:день|сутки|неделю|месяц)"
    r"|за (?:день|сутки|неделю|месяц) (?:\w+ )?(?:делаю|меряю|измеряю|проверяю)"
    # Another value too or instead, or a comparison.
    r"|average\w*|(?<!i )mean|minim\w*|maxim\w*|(?:hb)?a1c"
    r"|what (?:is|was|were) my (?:glucose|sugar)"
    r"|средн\w*|усредн\w*|миним\w*|максим\w*"
    r"|как(?:ой|ая|им) (?:\w+ )?(?:сахар|глюкоз)\w*"
    r"|more|most|less|least|fewer|больше|меньше|более|менее|чаще|реже"
    r")\b",
    re.IGNORECASE,
)
# "The average number of tests" and "my average, and how many readings".
_NUMBER_OF_MEASUREMENTS = re.compile(
    r"\bhow (?:many|much) (?:\w+ ){0,2}"
    r"(?:measurements|readings|tests|checks|records|entries|samples|values|times|data)\b"
    r"|\bnumber of (?:\w+ ){0,2}"
    r"(?:measurements|readings|tests|checks|records|entries)\b"
    r"|\b(?:measurement|reading|test)s? count\b"
    r"|\b(?:сколько|числ[оа]|количеств\w*|кол-во) (?:\w+ ){0,3}"
    r"(?:измерений|замеров|показаний|записей|проверок|тестов|данных|раз)\b",
    re.IGNORECASE,
)


def asks_for_another_number(text: str) -> bool:
    """Tell whether it cannot be about the number of all measurements of a period."""
    return _ANOTHER_NUMBER.search(text) is not None


def asks_for_a_number_of_measurements(text: str) -> bool:
    """Tell whether an average glucose cannot be all that is asked for."""
    return _NUMBER_OF_MEASUREMENTS.search(text) is not None


def names_part_of_time(text: str) -> bool:
    """The known periods and greetings have to be left out of the text."""
    return _PART_OF_TIME.search(text) is not None
