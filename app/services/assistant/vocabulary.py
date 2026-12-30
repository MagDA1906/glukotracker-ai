"""The wordings of periods, limits and everything else a question may consist of.

Russian and English, in lower case except for "May". The spelling "е" stands for "ё"
as well, and "-" for every dash.
"""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

# A match is the whole word or number, and not the 10 of 10%, 10.5 or 10:30.
_END = r"(?![\w%]|[.,:/-][0-9])"


class PhraseError(ValueError):
    """A phrase was recognised, but what it means is not clear."""


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?:{pattern}){_END}", re.IGNORECASE)


# Nominative or accusative, prepositional, instrumental and genitive.
_RUSSIAN_MONTHS = (
    ("январь", "январе", "январем", "января"),
    ("февраль", "феврале", "февралем", "февраля"),
    ("март", "марте", "мартом", "марта"),
    ("апрель", "апреле", "апрелем", "апреля"),
    ("май", "мае", "маем", "мая"),
    ("июнь", "июне", "июнем", "июня"),
    ("июль", "июле", "июлем", "июля"),
    ("август", "августе", "августом", "августа"),
    ("сентябрь", "сентябре", "сентябрем", "сентября"),
    ("октябрь", "октябре", "октябрем", "октября"),
    ("ноябрь", "ноябре", "ноябрем", "ноября"),
    ("декабрь", "декабре", "декабрем", "декабря"),
)
_ENGLISH_MONTHS = (
    ("january", "jan"),
    ("february", "feb"),
    ("march", "mar"),
    ("april", "apr"),
    ("may",),
    ("june", "jun"),
    ("july", "jul"),
    ("august", "aug"),
    ("september", "sept", "sep"),
    ("october", "oct"),
    ("november", "nov"),
    ("december", "dec"),
)
_MONTH_NUMBERS = {
    word: number
    for months in (_RUSSIAN_MONTHS, _ENGLISH_MONTHS)
    for number, words in enumerate(months, start=1)
    for word in words
}
_FORMS = tuple(zip(*_RUSSIAN_MONTHS, strict=True))
# As an answer writes them: "5 ноября" and "5 November".
RUSSIAN_MONTHS_OF_DATES = _FORMS[3]
ENGLISH_MONTHS = tuple(words[0].capitalize() for words in _ENGLISH_MONTHS)
_NAMED, _LOCATED, _COMPARED, _GENITIVE = ("|".join(form) for form in _FORMS)
_ENGLISH = "|".join(word for words in _ENGLISH_MONTHS for word in words)
_ENGLISH_WITHOUT_MAY = "|".join(
    word for words in _ENGLISH_MONTHS for word in words if word != "may"
)

_YEAR = r"(?:19|20)[0-9]{2}"
_RUSSIAN_YEAR = rf"{_YEAR}(?: (?:года|году|год|г)\b)?"

_NUMBERS = {
    word: number
    for number, words in enumerate(
        (
            "one один одну одна",
            "two два две двух",
            "three три трех",
            "four четыре четырех",
            "five пять пяти",
            "six шесть шести",
            "seven семь семи",
            "eight восемь восьми",
            "nine девять девяти",
            "ten десять десяти",
            "eleven одиннадцать",
            "twelve двенадцать",
        ),
        start=1,
    )
    for word in words.split()
}
_N = rf"[0-9]{{1,9}}|{'|'.join(_NUMBERS)}"

# The kind of period and how many of its units each unit is.
_UNITS = {
    "hour": ("last_hours", 1, r"hours?|h|час(?:а|ов)?|ч"),
    "day": ("last_days", 1, r"days?|день|дня|дней|сутки|суток"),
    "week": ("last_weeks", 1, r"weeks?|недел[юиья]"),
    "half": ("last_months", 6, r"полгода"),
    "month": ("last_months", 1, r"months?|месяц(?:а|ев)?"),
    "year": ("last_months", 12, r"years?|год|года|лет"),
}
_UNIT = "|".join(f"(?P<{unit}>{words})" for unit, (_, _, words) in _UNITS.items())

_IN = r"(?:(?:in|for|during|over|within|throughout|on|of) )?"


def _month_number(word: str) -> int:
    return _MONTH_NUMBERS[word.lower()]


def _year_in(match: re.Match[str], name: str) -> int | None:
    value = match.groupdict().get(name)
    return int(value[:4]) if value else None


def _read_last(match: re.Match[str]) -> dict[str, Any]:
    kind, size = next(
        (kind, size) for unit, (kind, size, _) in _UNITS.items() if match[unit]
    )
    number = match.groupdict().get("n") or "1"
    n = _NUMBERS.get(number.lower()) or int(number)
    if n == 0:
        raise PhraseError

    return {"period": kind, "n": n * size}


def _read_month(match: re.Match[str]) -> dict[str, Any]:
    return {
        "period": "month",
        "month": _month_number(match["month_name"]),
        "year": _year_in(match, "year_number"),
    }


def _read_year(match: re.Match[str]) -> dict[str, Any]:
    return {"period": "year", "year": _year_in(match, "year_number")}


def _read_dates(match: re.Match[str]) -> dict[str, Any]:
    """Read one day, or the first and the last. The last may have the month alone."""
    groups = match.groupdict()
    first = _month_number(groups.get("m1") or groups["m2"]), int(groups["d1"])
    first_year = _year_in(match, "y1")
    if not groups.get("d2"):
        return _dates(first, first, first_year)

    last = _month_number(groups.get("m2") or groups["m1"]), int(groups["d2"])
    last_year = _year_in(match, "y2")
    if last_year is not None:
        # The year is that of the end, and the period can cross into it.
        implied = last_year - (last < first)
        if first_year not in (None, implied):
            raise PhraseError
        first_year = implied

    return _dates(first, last, first_year)


def _dates(
    first: tuple[int, int], last: tuple[int, int], year: int | None
) -> dict[str, Any]:
    start, end = (f"{month:02}-{day:02}" for month, day in (first, last))
    return {"period": "dates", "start": start, "end": end, "year": year}


def _date_patterns() -> list[str]:
    def day(number: int) -> str:
        return rf"(?P<d{number}>[0-9]{{1,2}})(?:st|nd|rd|th|-?го|-?е)?"

    def day_first(number: int) -> str:
        """5 November 2025, 5 ноября 2025 года"""
        return (
            rf" (?:of )?(?P<m{number}>{_GENITIVE}|(?:{_ENGLISH})\b)"
            rf"(?:,? (?P<y{number}>{_RUSSIAN_YEAR}))?"
        )

    def month_first(number: int, *, optional: bool = False) -> str:
        """November 5, 2025"""
        month = rf"(?P<m{number}>{_ENGLISH})\.? (?:the )?"
        return (
            (rf"(?:{month})?" if optional else month)
            + day(number)
            + rf"(?:,? (?P<y{number}>{_YEAR}))?"
        )

    ranges = [
        # What opens a range and what stands between its days.
        (r"(?:from|с|со|от) (?:the )?", r"(?: ?- ?| (?:to|through|по|до) )(?:the )?"),
        (r"(?:between|между) (?:the )?", r" (?:and|и) (?:the )?"),
        (rf"(?:(?:за|в) |{_IN})(?:the )?", r" ?- ?"),
    ]
    patterns = []
    for opening, between in ranges:
        patterns += [
            rf"{opening}{day(1)}(?:{day_first(1)})?{between}{day(2)}{day_first(2)}",
            rf"{opening}{month_first(1)}{between}{month_first(2, optional=True)}",
        ]

    return [
        *patterns,
        # "5 to 12 November", but not "5 November to 12 November", which can be a
        # comparison.
        rf"{_IN}(?:the )?{day(1)} to {day(2)}{day_first(2)}",
        rf"(?:за |{_IN})(?:the )?{day(1)}{day_first(1)}",
        rf"{_IN}{month_first(1)}",
    ]


def _calendar_patterns() -> list[tuple[str, str]]:
    """The current week, month and year and the ones before them."""
    patterns = []
    units = {
        # Accusative, prepositional, nominative, instrumental, genitive.
        "week": ("неделю", "неделе", "неделя", "неделей", "недели"),
        "month": ("месяц", "месяце", "месяц", "месяцем", "месяца"),
        "year": ("год", "году", "год", "годом", "года"),
    }
    feminine = {
        "this": (r"эту|текущую", r"этой|текущей", r"эта|текущая", r"этой|текущей"),
        "previous": (
            r"прошлую|предыдущую",
            r"прошлой|предыдущей",
            r"прошлая|предыдущая",
            r"прошлой|предыдущей",
        ),
    }
    masculine = {
        "this": (r"этот|текущий", r"этом|текущем", r"этот|текущий", r"этим|текущим"),
        "previous": (
            r"прошлый|предыдущий",
            r"прошлом|предыдущем",
            r"прошлый|предыдущий",
            r"прошлым|предыдущим",
        ),
    }
    calendar = r"(?:календарн\w+ )?"
    for unit, forms in units.items():
        adjectives = feminine if unit == "week" else masculine
        for kind in ("this", "previous"):
            # "с" only with the instrumental: "с прошлой недели" is "since last week".
            prepositions = ("за", "на|в", "", "с|со")
            for preposition, adjective, noun in zip(
                prepositions, adjectives[kind], forms[:4], strict=True
            ):
                # Without one, "прошлой неделей" is no period.
                optional = "?" if preposition != "с|со" else ""
                patterns.append(
                    (
                        rf"(?:(?:{preposition}) ){optional}(?:{adjective}) "
                        rf"{calendar}{noun}",
                        f"{kind}_{unit}",
                    )
                )
        patterns += [
            (
                rf"с начала (?:(?:этой|этого|текущей|текущего) )?{calendar}{forms[4]}",
                f"this_{unit}",
            ),
            (
                rf"(?:since|from) (?:the )?(?:start|beginning) of (?:the |this )?"
                rf"(?:current |calendar )?{unit}",
                f"this_{unit}",
            ),
            (rf"{_IN}(?:the )?{unit} (?:so far|to date)", f"this_{unit}"),
            (
                rf"{_IN}(?:the )?(?:this|current) (?:calendar )?{unit}"
                r"(?: so far| to date)?",
                f"this_{unit}",
            ),
            # "The last week" is not here: it is counted back from now.
            (
                rf"{_IN}(?:last|(?:the )?previous|(?:the )?(?:last|previous) calendar)"
                rf"(?: calendar)? {unit}",
                f"previous_{unit}",
            ),
        ]

    return patterns


_FIXED_PATTERNS = [
    (r"за (?:все время|весь период|все данные)|по всем данным", "all_data"),
    (
        rf"{_IN}(?:all(?: of)? (?:the |my )*(?:data|time|measurements)|all-time)",
        "all_data",
    ),
    (rf"{_IN}yesterday|(?:за )?вчера|(?:за )?вчерашний день", "yesterday"),
    (r"(?:с|со) вчерашним днем", "yesterday"),
    (rf"{_IN}today|(?:за )?сегодня|(?:за )?сегодняшний день", "today"),
    (r"(?:с|со) сегодняшним днем", "today"),
]


def _fixed(kind: str) -> Callable[[re.Match[str]], dict[str, Any]]:
    return lambda _: {"period": kind}


_MONTH_YEAR = rf"(?:,? (?:of )?(?P<year_number>{_RUSSIAN_YEAR}))?"

# In this order: the first one that matches is used.
PERIODS: list[tuple[re.Pattern[str], Callable[[re.Match[str]], dict[str, Any]]]] = [
    (_compile(rf"(?:{pattern})(?:'s)?"), read)
    for pattern, read in [
        *((pattern, _read_dates) for pattern in _date_patterns()),
        *((pattern, _fixed(kind)) for pattern, kind in _calendar_patterns()),
        *((pattern, _fixed(kind)) for pattern, kind in _FIXED_PATTERNS),
        (
            rf"{_IN}(?:the )?(?:last|past|previous) (?P<n>{_N}) ?(?:{_UNIT})",
            _read_last,
        ),
        (rf"{_IN}(?:the (?:last|past)|past) (?:{_UNIT})", _read_last),
        (
            rf"(?:(?:за|в) )?последн(?:ие|их|ий|юю|яя) (?:(?P<n>{_N}) ?)?(?:{_UNIT})",
            _read_last,
        ),
        (
            rf"(?:(?:в|за) )?(?P<month_name>{_NAMED}|{_LOCATED}){_MONTH_YEAR}",
            _read_month,
        ),
        (rf"(?:с|со) (?P<month_name>{_COMPARED}){_MONTH_YEAR}", _read_month),
        (
            rf"{_IN}(?P<month_name>{_ENGLISH_WITHOUT_MAY})\.?{_MONTH_YEAR}",
            _read_month,
        ),
        # Also a verb, so it needs a preposition or its capital letter.
        (
            rf"(?:{_IN[:-1]}may(?! i\b)|(?-i:May(?! I\b)))"
            rf"{_MONTH_YEAR}",
            lambda match: {
                "period": "month",
                "month": 5,
                "year": _year_in(match, "year_number"),
            },
        ),
        (
            rf"(?:(?:(?:в|за) |{_IN})(?:the year )?(?P<year_number>{_YEAR})"
            rf"(?: (?:году|год|г)\b)?)",
            _read_year,
        ),
        (rf"(?:с|со) (?P<year_number>{_YEAR}) годом", _read_year),
    ]
]

_LIMIT = r"[0-9]{1,2}(?:[.,][0-9]{1,2})?"
_GLUCOSE = r"(?: ?(?:mmol(?:/l)?|ммоль(?:/л)?))"
# "Above 10 hours" is about a duration, and "from 4 to 8 November" about dates.
_NOT_GLUCOSE = (
    r"(?! ?(?:%|percent|процент|hour|hr|h\b|min|day|week|month|year|times?\b"
    r"|час|ч\b|мин|дн|ден|сут|недел|мес|год|лет|раз|mg|мг"
    rf"|{_GENITIVE}|{_ENGLISH}))"
)


def _read_limits(match: re.Match[str]) -> dict[str, Decimal]:
    return {
        name: Decimal(value.replace(",", "."))
        for name, value in match.groupdict().items()
        if value is not None
    }


def _compile_limit(pattern: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?:{pattern})(?![\w%]|[.,:/-][0-9]){_NOT_GLUCOSE}", re.IGNORECASE
    )


# TargetRange has the names of the groups.
_BOTH = rf"(?P<lower_bound>{_LIMIT})%s(?P<upper_bound>{_LIMIT})"
LIMITS: list[tuple[re.Pattern[str], Callable[[re.Match[str]], dict[str, Decimal]]]] = [
    (_compile_limit(pattern), _read_limits)
    for pattern in [
        rf"(?:between|между) {_BOTH % ' (?:and|и) '}{_GLUCOSE}?",
        rf"(?:from|от) {_BOTH % ' (?:to|до) '}{_GLUCOSE}?",
        rf"(?:within|(?:in )?(?:the |a |my )?(?:target )?range(?: of)?"
        rf"|(?:в )?(?:целев\w+ )?(?:диапазоне?|пределах))"
        rf" {_BOTH % '(?: ?- ?| to | до )'}{_GLUCOSE}?",
        rf"{_BOTH % '(?: ?- ?| to | до )'}{_GLUCOSE}",
        rf"(?:above|over|higher than|more than|greater than|выше|больше|более|свыше|>)"
        rf"(?:,? чем)? ?(?P<upper_bound>{_LIMIT}){_GLUCOSE}?",
        rf"(?:below|under|lower than|less than|ниже|меньше|менее|<)"
        rf"(?:,? чем)? ?(?P<lower_bound>{_LIMIT}){_GLUCOSE}?",
    ]
]

# Whole phrases of words that would be dangerous alone: "hours", "time" with "all".
PHRASES = [
    _compile(pattern)
    for pattern in [
        r"good (?:morning|afternoon|evening|day)|добр(?:ое|ый|ого) (?:утро|день|вечер)",
        r"(?:may|could) (?:i|you) (?:ask|know|see|tell|show)",
        r"(?:how many|number of) (?:hours|minutes)(?: and minutes)?",
        r"in (?:hours|minutes)(?: and minutes)?",
        r"сколько (?:часов|минут)(?: и минут)?|в (?:часах|минутах)(?: и минутах)?",
        r"how (?:long|much time|often|much|many|high|low|did)|сколько времени"
        r"|как (?:часто|долго|много)",
        r"what part of the time|какую часть времени|какая часть времени",
        r"(?:for |over )?(?:what|which) (?:period|time range|dates)",
        r"(?:за )?как(?:ой|ие) (?:период|даты)",
        # About the Data Range.
        r"(?:when|since when|until when) (?:does|did|do) (?:my |the )?"
        r"(?:data|measurements) (?:start|begin|end)",
        r"когда (?:начинаются|начались|заканчиваются|закончились)"
        r"(?: мои)? (?:данные|измерения)",
        r"(?:when|what|how) (?:was|is|were|are)|(?:what|how)'s"
        r"|когда (?:был|была|было|были)",
        r"(?:the |my )?(?:first|last|latest) measurement"
        r"|(?:перво|последн)(?:е|ее) измерение",
        r"on average|в среднем|in percent|в процентах|в %|as a percentage",
        r"out of|outside(?: of)?|вне|за пределами",
        r"(?:with)?in(?: the| my)? (?:target )?range",
        r"в(?: моем)? (?:целевом )?диапазоне",
        r"difference between",
        r"(?:what|how) about|как (?:из)?мен(?:ял|ил)(?:ся|ась|ось|ись)",
        r"у меня|по сравнению|compared (?:to|with)|in comparison (?:to|with)",
    ]
]

COMPARE = frozenset(
    "compare compared comparison сравни сравните сравнить сравнению".split()
)
# Between two periods they show that both are meant.
CONNECTORS = frozenset("and or with than to vs versus и или а чем".split())
# None of them says anything about time.
WORDS = (
    frozenset(
        """
        a an the my me i i've i'm was were is are has have had been be do does did
        what which show give tell compare please you hi hello thanks thank
        average mean minimum maximum min max lowest highest low high lower higher
        glucose sugar blood level levels value values reading readings data dataset
        time range target percentage percent share within below above under in of for
        at on more less much better worse difference it there
        measurements measurement mmol/l mmol tir cover covers covered spend spent
        go change changed any get got many

        сколько насколько
        какой какая какие какое какую какова каков каким какими был была было были
        есть ли мой моя мои мое моей моего мне я мы покажи покажите скажи скажите дай
        дайте сравни сравните сравнить сравнению пожалуйста привет здравствуйте
        спасибо средний средняя среднее среднюю средние среднего минимум максимум
        минимальный максимальный минимальная максимальная минимальное максимальное
        минимальную максимальную самый самая самое самую высокий низкий высокая низкая
        высокое низкое высокую низкую высоким низким выше ниже больше меньше чаще реже
        лучше хуже сахар сахара сахаром глюкоза глюкозы глюкозу глюкозой уровень
        уровня значение значения показатель показатели крови время времени процент
        процента процентов доля долю диапазон диапазона диапазоном целевой целевого
        целевым провел провела находился находилась разница разницу отличается
        изменился изменилась изменилось измерений измерения данные данных
        ммоль/л ммоль часть
        """.split()
    )
    | CONNECTORS
    | COMPARE
)
