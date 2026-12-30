"""The wordings of periods, and the words that say something about time.

Russian and English, in lower case except for "May". The spelling "е" stands for "ё"
as well, and "-" for every dash.
"""

import re
from collections.abc import Callable
from datetime import date, timedelta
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
# As in "в ноябре".
RUSSIAN_MONTHS_OF_PLACE = _FORMS[1]
ENGLISH_MONTHS = tuple(words[0].capitalize() for words in _ENGLISH_MONTHS)
_NAMED, _LOCATED, _COMPARED, _GENITIVE = ("|".join(form) for form in _FORMS)
_ENGLISH = "|".join(word for words in _ENGLISH_MONTHS for word in words)
_ENGLISH_WITHOUT_MAY = "|".join(
    word for words in _ENGLISH_MONTHS for word in words if word != "may"
)

_YEAR = r"(?:19|20)[0-9]{2}"
_RUSSIAN_YEAR = rf"{_YEAR}(?:-?(?:й|го|м))?(?: (?:года|году|год|г)\b)?"

_NUMBERS = {
    word: number
    for number, words in enumerate(
        (
            "one один одну одна",
            "two два две двух двое",
            "three три трех трое",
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
} | {
    "fourteen": 14,
    "четырнадцать": 14,
    "twenty": 20,
    "двадцать": 20,
    "thirty": 30,
    "тридцать": 30,
    "sixty": 60,
    "шестьдесят": 60,
    "ninety": 90,
    "девяносто": 90,
}
_N = rf"[0-9]{{1,9}}|{'|'.join(_NUMBERS)}"

# The kind of period and how many of its units each unit is.
_UNITS = {
    "hour": ("last_hours", 1, r"hours?|hrs?|h|час(?:а|ов)?|ч"),
    "day": ("last_days", 1, r"days?|день|дня|дней|суток"),
    "day_and_night": ("last_hours", 24, r"сутки"),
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

    return {"kind": kind, "n": n * size}


def _read_month(match: re.Match[str]) -> dict[str, Any]:
    return {
        "kind": "month",
        "month": _month_number(match["month_name"]),
        "year": _year_in(match, "year_number"),
    }


def _read_year(match: re.Match[str]) -> dict[str, Any]:
    return {"kind": "year", "year": _year_in(match, "year_number")}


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
    return {"kind": "dates", "start": start, "end": end, "year": year}


def _read_night(match: re.Match[str]) -> dict[str, Any]:
    """Read the day of its morning: from 5 to 6 November it is the 6th."""
    period = _read_dates(match)
    start, end, year = period["start"], period["end"], period["year"]
    if start == end:
        return {"kind": "night", "day": end, "year": year}
    if not _follows(start, end):
        raise PhraseError

    if year is not None and end < start:
        year += 1
    return {"kind": "night", "day": end, "year": year}


def _follows(day: str, other: str) -> bool:
    """Tell whether it is the next day, in a leap year or in another one."""
    for year in (2024, 2025):
        try:
            following = date.fromisoformat(f"{year}-{day}") + timedelta(days=1)
        except ValueError:
            continue
        if f"{following:%m-%d}" == other:
            return True
    return False


def _unclear(_: re.Match[str]) -> dict[str, Any]:
    raise PhraseError


def _day(number: int) -> str:
    return rf"(?P<d{number}>[0-9]{{1,2}})(?:st|nd|rd|th|-?го|-?е)?"


def _day_first(number: int) -> str:
    """What follows the day in 5 November 2025 and 5 ноября 2025 года"""
    return (
        rf" (?:of )?(?P<m{number}>{_GENITIVE}|(?:{_ENGLISH})\b)"
        rf"(?:,? (?P<y{number}>{_RUSSIAN_YEAR}))?"
    )


def _month_first(number: int, *, optional: bool = False) -> str:
    """November 5, 2025"""
    month = rf"(?P<m{number}>{_ENGLISH})\.? (?:the )?"
    return (
        (rf"(?:{month})?" if optional else month)
        + _day(number)
        + rf"(?:,? (?P<y{number}>{_YEAR}))?"
    )


def _date_patterns() -> list[str]:
    ranges = [
        # What opens a range and what stands between its days.
        (r"(?:from|с|со|от) (?:the )?", r"(?: ?- ?| (?:to|through|по|до) )(?:the )?"),
        (r"(?:between|между) (?:the )?", r" (?:and|и) (?:the )?"),
        (rf"(?:(?:за|в) |{_IN})(?:the )?", r" ?- ?"),
        (r"за ", r" по "),
        (r"for (?:the )?", r" (?:to|through) (?:the )?"),
    ]
    patterns = []
    for opening, between in ranges:
        patterns += [
            rf"{opening}{_day(1)}(?:{_day_first(1)})?{between}{_day(2)}{_day_first(2)}",
            rf"{opening}{_month_first(1)}{between}{_month_first(2, optional=True)}",
        ]

    return [
        *patterns,
        # "5 to 12 November", but not "5 November to 12 November", which can be a
        # comparison.
        rf"{_IN}(?:the )?{_day(1)} to {_day(2)}{_day_first(2)}",
        rf"(?:за |{_IN})(?:the )?{_day(1)}{_day_first(1)}",
        rf"{_IN}{_month_first(1)}",
    ]


def _night_patterns() -> list[str]:
    """The night of one day, or from one day to the next."""
    russian = rf"{_day(1)}{_day_first(1)}"
    english = [russian, _month_first(1)]
    to = r" (?:to|and) (?:the )?"
    night = r"(?:(?:on|in|during|for|at) )?(?:the )?night"
    return [
        rf"(?:(?:в|за) )?ноч(?:ь|ью) (?:с|со) {_day(1)}(?:{_day_first(1)})?"
        rf" на {_day(2)}{_day_first(2)}",
        rf"(?:(?:в|за) )?ноч(?:ь|ью) (?:на )?{russian}",
        rf"{russian},? ночью",
        rf"{night} (?:from|of|between) (?:the )?{_day(1)}(?:{_day_first(1)})?"
        rf"{to}{_day(2)}{_day_first(2)}",
        rf"{night} (?:from|of|between) {_month_first(1)}{to}"
        rf"{_month_first(2, optional=True)}",
        *(rf"{night} (?:of|on) (?:the )?{day}" for day in english),
        *(rf"(?:on )?(?:the )?{day},? at night" for day in english),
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
        if unit != "year":
            # "С прошлой недели" is left with its "с", which makes it unclear.
            genitive = {
                "this": "этой|текущей|этого|текущего",
                "previous": "прошлой|предыдущей|прошлого|предыдущего",
            }
            patterns += [
                (
                    rf"(?:в течение )?(?:{adjective}) {calendar}{forms[4]}",
                    f"{kind}_{unit}",
                )
                for kind, adjective in genitive.items()
            ]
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
    (
        r"ночью сегодня|(?:(?:сегодня|этой|прошлой|минувшей|сегодняшней) )?ночью"
        r"|за ночь"
        r"|(?:за|в) (?:эту|прошлую|минувшую|сегодняшнюю|последнюю) ночь"
        r"|(?:(?:during|for) )?last night",
        "night",
    ),
    (rf"{_IN}yesterday|(?:за )?вчера|(?:за )?вчерашний день", "yesterday"),
    (r"(?:с|со) вчерашним днем", "yesterday"),
    (rf"{_IN}today|(?:за )?сегодня|(?:за )?сегодняшний день", "today"),
    (r"(?:с|со) сегодняшним днем", "today"),
    (r"за день|for the day", "today"),
]


def _fixed(kind: str) -> Callable[[re.Match[str]], dict[str, Any]]:
    return lambda _: {"kind": kind}


_MONTH_YEAR = rf"(?:,? (?:of )?(?P<year_number>{_RUSSIAN_YEAR}))?"

# In this order: the first one that matches is used.
PERIODS: list[tuple[re.Pattern[str], Callable[[re.Match[str]], dict[str, Any]]]] = [
    (_compile(rf"(?:{pattern})(?:'s)?"), read)
    for pattern, read in [
        # The night before yesterday's day or the one after it.
        (
            r"вчера ночью|ночью вчера|(?:за )?вчерашн\w+ ноч\w+|yesterday night",
            _unclear,
        ),
        *((pattern, _read_night) for pattern in _night_patterns()),
        *((pattern, _read_dates) for pattern in _date_patterns()),
        *((pattern, _fixed(kind)) for pattern, kind in _calendar_patterns()),
        *((pattern, _fixed(kind)) for pattern, kind in _FIXED_PATTERNS),
        (
            rf"{_IN}(?:the )?(?:last|past|previous) (?P<n>{_N}) ?(?:{_UNIT})",
            _read_last,
        ),
        (rf"{_IN}(?:the (?:last|past)|past) (?:{_UNIT})", _read_last),
        (
            rf"{_IN}(?:the )?(?:last|past) half(?: a)? year|(?:for|over) half a year",
            lambda _: {"kind": "last_months", "n": 6},
        ),
        (
            r"(?:(?:за|в|в течение) )?последн(?:ие|их|ий|юю|яя|ей|его)"
            rf" (?:(?P<n>{_N}) ?)?(?:{_UNIT})",
            _read_last,
        ),
        (
            rf"(?:(?:в|за) )?(?P<month_name>{_NAMED}|{_LOCATED})(?: месяце?)?"
            rf"{_MONTH_YEAR}",
            _read_month,
        ),
        (rf"(?:с|со) (?P<month_name>{_COMPARED}){_MONTH_YEAR}", _read_month),
        (
            rf"{_IN}(?:the month of )?(?P<month_name>{_ENGLISH_WITHOUT_MAY})\.?"
            rf"{_MONTH_YEAR}",
            _read_month,
        ),
        # Also a verb, so it needs a preposition or its capital letter.
        (
            rf"(?:{_IN[:-1]}may(?! (?:i|we|you)\b)|(?-i:May(?! (?:I|we|you)\b))"
            rf"|may(?=,? (?:of )?{_YEAR}))"
            rf"{_MONTH_YEAR}",
            lambda match: {
                "kind": "month",
                "month": 5,
                "year": _year_in(match, "year_number"),
            },
        ),
        (
            rf"(?:(?:(?:в|за) |{_IN})(?:the year )?"
            rf"(?P<year_number>{_RUSSIAN_YEAR}))",
            _read_year,
        ),
        (rf"(?:с|со) (?P<year_number>{_YEAR}) годом", _read_year),
        # After the years, because of "за 2025 год".
        (rf"(?:за|for|over|within|during) (?P<n>{_N}) ?(?:{_UNIT})", _read_last),
        (rf"(?:за|(?:for|over) (?:an?|the)) (?:{_UNIT})", _read_last),
        (
            rf"в течение (?=недели|месяца|года)(?:{_UNIT})",
            _read_last,
        ),
    ]
]


def words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


# What is left of a time after the known periods are left out. Not "часть".
_TIMES = (
    r"january|february|march|april|june|july|august|september|october|november"
    r"|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|week\w*|month\w*|year\w*"
    r"|yesterday\w*|today\w*|tomorrow|tonight|days?|daily|day-?time|hour\w*|minutes?"
    r"|mornings?|nights?|overnight|evenings?|afternoons?|spring|summer|autumn|winter"
    r"|recent\w*|earlier|ago|decades?|centur\w+|fortnight\w*|weekends?|holidays?"
    # A part of a period, or what is around it: "before November".
    r"|before|after|until|till|early|late(?:st|r)?|beginning|start|middle|end|except"
    r"|excluding|apart|besides|lunch\w*|dinner\w*|breakfast\w*|noon|midnight|moment\w*"
    r"|до|после|перед|накануне|кроме|исключая|начал[оеау]м?(?! периода)|конц\w+|конец"
    r"|середин\w+|обед\w*|ужин\w*|завтрак\w*|полдень|полноч\w+|праздник\w*"
    r"|отпуск\w*|момент\w*"
    r"|(?:январ|феврал|март|апрел|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*"
    r"|ма[йяе]|маем|майск\w+|недел\w+|месяц\w*|месячн\w+|год(?:а|у|ы|ов|ом|е)?|лет"
    r"|годов\w+|день|дн(?:я|е|ю|и|ей|ем|ям|ями|ях)|дневн\w+|сут(?:ки|ок|кам|ками|ках)"
    r"|суточн\w+|ежедневн\w+|час(?!т)\w*|минут\w*|вчера\w*|сегодня\w*|завтра\w*"
    r"|позавчера|понедельник\w*|вторник\w*|сред[уы]|четверг\w*|пятниц\w*|суббот\w*"
    r"|воскресен\w*|выходн\w+|будн\w+|утр\w+|ноч\w+|вечер\w*|зим\w+|весн\w+|летом"
    r"|осен\w+|недавн\w+|раньше|ранее|назад|полгода|квартал\w*"
    r"|semester\w*|trimester\w*|eve|полмесяца|полдня|полугод\w+|полнедели|декад\w+"
    r"|семестр\w*|триместр\w*|янв|фев|мар|апр|авг|сент?|окт|нояб?|дек"
)
TIME_WORDS = words(_TIMES)
# In a question these can change the period as well. An answer may have some of them,
# and others are checked there for another reason.
DOUBTFUL_WORDS = words(
    rf"{_TIMES}|last|past|previous|prior|next|current\w*|right now|now|lately|first"
    r"|mid|half|quarter\w*|q[1-4]|couple|several|each|every|per(?! lit)|since|while"
    r"|when(?:ever)?|during|without|onwards?|[mywq]td|christmas|easter|birthday\w*"
    r"|vacations?|trips?|seasons?|term|fall|ramadan|thanksgiving|h[12]"
    # An open bound, a part or an exclusion.
    r"|starting|beyond|forwards?|present|parts?|portions?|rest|remain\w+|thirds?"
    r"|fractions?|bulk|ignoring|counting|outside|minus|skipping"
    r"|omitting|leaving|other than|aside"
    r"|последн\w+|прошл\w+|прошедш\w+|предыдущ\w+|позапрошл\w+|следующ\w+|текущ\w+"
    r"|нынешн\w+|настоящ\w+|сейчас|перв\w+|половин\w*|пар[аыуе]|нескольк\w+|кажд\w+"
    r"|пока|когда|если|без|между|с тех пор|во время|рождеств\w*|пасх\w+|каникул\w*"
    r"|поездк\w+|лет[оау]|сезон\w*|рамадан\w*"
    r"|далее|дальше|позже|позднее|начиная|част(?:ь|и|ью)|остат\w+|осталь?н\w+"
    r"|трет(?:ь|и|ью)|четверт(?:ь|и|ью)|исключени\w+|считая|помимо|вычет\w*|вне"
)
