"""Reads which values a question asks for. The model has no part in this.

Every word of the question is already understood (see questions.py), so what is left to
decide is what the words mean together. A word that hints at a value without telling
which one makes the question unclear: a guess would answer another question.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, StrEnum
from itertools import pairwise


class Statistic(StrEnum):
    MEAN = "mean"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    MEASUREMENT_COUNT = "measurement_count"


class RangePart(StrEnum):
    IN_RANGE = "in_range"
    BELOW_RANGE = "below_range"
    ABOVE_RANGE = "above_range"


class RangeUnit(StrEnum):
    PERCENTAGE = "percentage"
    DURATION = "duration"


@dataclass(frozen=True)
class Values:
    """Values that a question asks for or that the model chose."""

    statistics: frozenset[Statistic] = frozenset()
    # How much of the time, each with its unit.
    time_in_range: frozenset[tuple[RangePart, RangeUnit]] = frozenset()
    data_range: bool = False

    def __or__(self, other: "Values") -> "Values":
        return Values(
            self.statistics | other.statistics,
            self.time_in_range | other.time_in_range,
            self.data_range or other.data_range,
        )

    def __sub__(self, other: "Values") -> "Values":
        return Values(
            self.statistics - other.statistics,
            self.time_in_range - other.time_in_range,
            self.data_range and not other.data_range,
        )

    def __bool__(self) -> bool:
        return bool(self.statistics or self.time_in_range or self.data_range)

    def __str__(self) -> str:
        """Name them as the tools do, always in the same order."""
        return ", ".join(
            [
                *(value for value in Statistic if value in self.statistics),
                *(
                    f"{part} as {unit}"
                    for part in RangePart
                    for unit in RangeUnit
                    if (part, unit) in self.time_in_range
                ),
                *(["the Data Range"] if self.data_range else []),
            ]
        )

    @classmethod
    def of_time_in_range(
        cls, parts: Iterable[RangePart], units: Iterable[RangeUnit]
    ) -> "Values":
        return cls(
            time_in_range=frozenset((part, unit) for part in parts for unit in units)
        )


# What a general question gets. Nobody chooses it anew, so that the same question
# always has the same answer.
SUMMARY_OF_ONE_PERIOD = Values(
    frozenset({Statistic.MEAN, Statistic.MINIMUM, Statistic.MAXIMUM})
) | Values.of_time_in_range(tuple(RangePart), (RangeUnit.PERCENTAGE,))
SUMMARY_OF_SEVERAL_PERIODS = Values(
    frozenset({Statistic.MEAN})
) | Values.of_time_in_range((RangePart.IN_RANGE,), (RangeUnit.PERCENTAGE,))


@dataclass(frozen=True)
class QuestionValues:
    values: Values
    # The question names none, so these are the fixed summary.
    general: bool = False


class Unclear(Enum):
    """What the question leaves open."""

    # A percentage or a duration of what?
    SHARE = "share"
    # The Target Range, or from the minimum to the maximum?
    RANGE = "range"
    # The time above 8, or whether the average is above 8?
    TOGETHER = "together"
    # High on average, at most or most of the time?
    LEVEL = "level"
    COMPARISON = "comparison"
    # Single measurements, or how many there are?
    MEASUREMENTS = "measurements"
    # The Data Range is that of the whole Dataset.
    DATA_RANGE = "data range"
    NOTHING = "nothing"


# What questions.py puts in place of a period and of limits.
PERIOD_MARK = "<period>"
BETWEEN_MARK = "<between>"
ABOVE_MARK = "<above>"
BELOW_MARK = "<below>"

_AND = r"(?:and|or|и|или)"
_TARGET_RANGE = (
    r"(?:(?: (?:the|my|a|моего))*(?: (?:target|целев\w+))? (?:range|диапазон\w*)"
    rf"(?: of)?(?:[ (,]*{BETWEEN_MARK})?|[ (]*{BETWEEN_MARK})"
)
_ABOVE = r"(?:above|higher than|more than|выше|больше|более)"
_BELOW = r"(?:below|under|lower than|less than|ниже|меньше|менее)"
_IN = r"(?:with)?in"
# After "above" in "above and below the range".
_LISTED = rf"(?=(?:(?:,? {_AND}|,) (?:{_ABOVE}|{_BELOW}|{_IN}))+{_TARGET_RANGE})"
_SUBJECT = (
    r"glucose|sugar|blood|levels?|values?|readings?|data(?:set)?|сахар\w*"
    r"|глюкоз\w+|уров\w+|значени\w+|показател\w+|данны\w+|крови"
)

# At each position the first one that matches is used.
_WORDINGS = {
    "data_range": (
        r"(?:what|which) (?:period|time range|dates)|как(?:ой|ие) (?:период|даты)"
        r"|(?:since when|until when|when) (?:does|did|do) (?:my |the )?"
        r"(?:data|measurements) (?:start|begin|end)"
        r"|когда (?:начинаются|начались|заканчиваются|закончились)"
        r"(?: мои)? (?:данные|измерения)"
        r"|when (?:was|is) (?:the |my )?(?:first|last|latest) measurement"
    ),
    "count": (
        r"(?:how many|number of|сколько)"
        r"(?: (?:glucose|sugar|blood|my|the|у|меня|было|были|есть))*"
        r" (?:measurements?|readings?|values|измерени\w+|значени\w+)"
    ),
    "outside": rf"(?:out of|outside(?: of)?|вне|за пределами){_TARGET_RANGE}",
    "above": rf"{_ABOVE}(?:{_TARGET_RANGE}|{_LISTED})|{ABOVE_MARK}",
    "below": rf"{_BELOW}(?:{_TARGET_RANGE}|{_LISTED})|{BELOW_MARK}",
    "in": (
        rf"{_IN}(?:{_TARGET_RANGE}|(?: (?:the|my))? target|{_LISTED})"
        rf"|в(?: моем)?(?: целевом)? диапазоне(?:[ (,]*{BETWEEN_MARK})?"
        rf"|(?:range(?: of)?|диапазон\w*)[ (]*{BETWEEN_MARK}|{BETWEEN_MARK}"
    ),
    "tir": r"tir",
    # Time in Range is a share of the time, not of the measurements.
    "share_of_measurements": (
        r"(?:percentage|percent|share|процент\w*|дол[яю]|част[ьи])"
        r"(?: (?:of|the|my|all|моих|glucose|sugar))*"
        r" (?:measurements|readings|values|измерений|значений)"
    ),
    "in_percent": r"in percent|as a percentage|в процентах|в %",
    "percentage": (
        r"(?:(?:how many|сколько) )?(?:percent(?:age)?|share|процент\w*|дол[яю])"
        r"|(?:how much|what part) of (?:the |my )?time|част[ьи]|how often|как часто"
    ),
    "duration": (
        r"(?:(?:how many|number of|in|сколько|в) )?"
        r"(?:hours|minutes|час(?:ов|ах)|минут(?:ах)?)"
    ),
    "how_long": (
        r"how (?:long|much time)|как (?:долго|много времени)"
        rf"|сколько(?: (?:я|был|была|провел|провела|{PERIOD_MARK}))* времени"
    ),
    "time": r"time|врем\w+",
    "on_average": r"on average|в среднем",
    "mean": r"average|mean|средн\w+",
    "minimum": (
        r"minimum|min|lowest|минимум|минимальн\w+|сам\w+ низк\w+"
        r"|how low(?= did\b.* (?:go|get)\b)"
    ),
    "maximum": (
        r"maximum|max|highest|максимум|максимальн\w+|сам\w+ высок\w+"
        r"|how high(?= did\b.* (?:go|get)\b)"
    ),
    "range": r"range|target|диапазон\w*|целев\w+",
    "comparison": (
        r"compar\w+|higher|lower|more|less|better|worse|difference|than|vs|versus"
        r"|chang\w+|сравн\w+|выше|ниже|больше|меньше|чаще|реже|лучше|хуже|чем"
        r"|разниц\w|отличается|(?:из)?мен(?:ял|ил)\w+"
    ),
    "level": r"high|low|above|below|under|высок\w+|низк\w+",
    "single": (
        r"(?:first|last|latest) measurement|(?:перво|последн)(?:е|ее) измерение"
        r"|(?:how much|сколько)(?: my| у меня)? (?:data|данных)|how many|number of"
    ),
    "coverage": r"cover\w*",
    "measurements": r"measurements?|измерени\w+",
    "subject": _SUBJECT,
    "period": PERIOD_MARK,
}
_WORDING = re.compile(
    rf"(?<!\w)(?:{'|'.join(f'(?P<{n}>{p})' for n, p in _WORDINGS.items())})(?!\w)",
    re.IGNORECASE,
)
# "What does it mean?" is not about the mean.
_ASKS_MEANING = re.compile(r"\b(?:do|does)\b.*\bmean\W*$", re.IGNORECASE)
_CONNECTOR = re.compile(rf"[,;.?!]|(?<!\w)(?:{_AND}|а)(?!\w)", re.IGNORECASE)

_PARTS = {
    "in": {RangePart.IN_RANGE},
    "tir": {RangePart.IN_RANGE},
    "below": {RangePart.BELOW_RANGE},
    "above": {RangePart.ABOVE_RANGE},
    "outside": {RangePart.BELOW_RANGE, RangePart.ABOVE_RANGE},
}
_STATISTICS = {
    "mean": Statistic.MEAN,
    "on_average": Statistic.MEAN,
    "minimum": Statistic.MINIMUM,
    "maximum": Statistic.MAXIMUM,
    "count": Statistic.MEASUREMENT_COUNT,
}
_SHARES = {"in_percent", "percentage", "duration", "how_long", "time", "tir"}
# What has to be joined by "and" with a wording of another kind.
_KINDS = {
    "data_range": "data range",
    "mean": "mean",
    "on_average": "mean",
    "minimum": "extreme",
    "maximum": "extreme",
    "count": "count",
    **dict.fromkeys(
        ("in_percent", "percentage", "duration", "how_long", *_PARTS), "time in range"
    ),
}


def read_values(
    text: str, *, period_count: int, all_data: bool
) -> QuestionValues | Unclear:
    """Read them from a question with the marks above instead of periods and limits.

    Its words have to be known already. all_data tells that it names no other period.
    """
    found = [
        (match.lastgroup or "", match.start(), match.end())
        for match in _WORDING.finditer(text)
    ]
    names = {name for name, _, _ in found}
    statistics = {_STATISTICS[name] for name in names & _STATISTICS.keys()}
    parts = {part for name in names & _PARTS.keys() for part in _PARTS[name]}

    if _ASKS_MEANING.search(text):
        return Unclear.NOTHING
    if names & {"single", "share_of_measurements"} or (
        "coverage" in names and "data_range" not in names
    ):
        return Unclear.MEASUREMENTS
    if "data_range" in names and not all_data:
        return Unclear.DATA_RANGE
    if "range" in names:
        return Unclear.RANGE
    if names & _SHARES and not parts:
        return Unclear.SHARE
    if (
        (statistics and parts and not names & _SHARES)
        or ("on_average" in names and parts)
        or not _are_joined(text, found)
    ):
        return Unclear.TOGETHER

    values = Values(
        frozenset(statistics), data_range="data_range" in names
    ) | Values.of_time_in_range(parts, _read_units(names))
    if "comparison" in names and period_count == 1 and len(statistics | parts) < 2:
        return Unclear.COMPARISON
    if values:
        return QuestionValues(values)
    if "level" in names:
        return Unclear.LEVEL
    if "measurements" in names:
        return Unclear.MEASUREMENTS
    if names.isdisjoint({"subject", "comparison", "period"}):
        return Unclear.NOTHING

    return QuestionValues(
        SUMMARY_OF_ONE_PERIOD if period_count == 1 else SUMMARY_OF_SEVERAL_PERIODS,
        general=True,
    )


def _are_joined(text: str, found: list[tuple[str, int, int]]) -> bool:
    """Tell whether values of different kinds are listed, as in "average and maximum".

    Otherwise one can say something about the other: "is my average above 8", "my
    average time in range", "my highest average".
    """
    named = [mention for mention in found if mention[0] in _KINDS]
    return all(
        _KINDS[first] == _KINDS[second] or _CONNECTOR.search(text, end, start)
        for (first, _, end), (second, start, _) in pairwise(named)
    )


def _read_units(names: set[str]) -> set[RangeUnit]:
    units = set()
    if names & {"in_percent", "percentage"}:
        units.add(RangeUnit.PERCENTAGE)
    # "How long, in percent" asks only for a percentage.
    if "duration" in names or ("how_long" in names and "in_percent" not in names):
        units.add(RangeUnit.DURATION)

    return units or {RangeUnit.PERCENTAGE}
