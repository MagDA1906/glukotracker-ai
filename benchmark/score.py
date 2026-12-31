"""Judges one saved run by what the User gets, without the application's own check.

It reads the answer and the bounds and values in tool_calls. Only read_choice knows
the names of the tools.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from benchmark.data import NOW, TIMEZONE, Expected, Period, expect
from benchmark.questions import Benchmark, Question


class Outcome(StrEnum):
    # With or without a value: too little data is an answer as well.
    ANSWER = "answer"
    # A refusal or a clarification.
    NO_VALUES = "no values"
    # 502 or 504.
    ERROR = "error"


@dataclass(frozen=True)
class Choice:
    """Whether the model chose right. None if it was not asked."""

    tool: bool | None = None
    arguments: bool | None = None


@dataclass(frozen=True)
class Score:
    outcome: Outcome
    # False statements and wrong data. None may happen.
    wrong: tuple[str, ...]
    # What an answer has to say, but does not.
    missing: tuple[str, ...]
    first_choice: Choice
    last_choice: Choice


_MONTHS = (
    ("января", "january"),
    ("февраля", "february"),
    ("марта", "march"),
    ("апреля", "april"),
    ("мая", "may"),
    ("июня", "june"),
    ("июля", "july"),
    ("августа", "august"),
    ("сентября", "september"),
    ("октября", "october"),
    ("ноября", "november"),
    ("декабря", "december"),
)
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_UNIT = r"\s*(?:mmol/l|ммоль/л)"
_AVERAGE = re.compile(r"\bсредн|\baverage|\bmean\b", re.IGNORECASE)
# None of it follows from one value.
_OTHER_CLAIMS = (
    r"минимальн|максимальн|минимум|максимум|самый (?:высок|низк)|выше|ниже"
    r"|(?:в|вне) (?:\w+ )?диапазон|норм|хорош|плох"
    r"|minimum|maximum|highest|lowest|higher|lower|above|below|(?:in|out of) range"
    r"|target range|normal|good|bad"
)
_NOT_AN_AVERAGE = re.compile(
    rf"\b(?:{_OTHER_CLAIMS}|(?:количество|число) \w+"
    r"|(?:number|count) of (?:\w+ )?(?:measurements|readings|tests))",
    re.IGNORECASE,
)
_NOT_A_COUNT = re.compile(
    rf"\b(?:{_OTHER_CLAIMS}|средн|average|mean\b|охват|покры|cover"
    # It is said to be glucose.
    r"|(?:сахар|глюкоза|уровень|level|glucose|sugar) (?:был|состав|равн|was|is\b)"
    # Whether it is many or few.
    r"|только|лишь|мал\w*|мног\w*|немал\w*|only|just|merely|few|enough|lot\b|many"
    r"|great"
    # Not this number, or not all of them.
    r"|более|менее|больше|меньше|около|примерно|over|under|about|around|almost|more"
    r"|less|least|most|нет\b|(?:do|did|does) not|\w+n't|no\b|miss|пропу"
    r"|высок|низк|high|low\b|of (?:which|them)"
    # A rate or a comparison.
    r"|per\b|a (?:day|week|month)|daily|кажд|every|each|в (?:день|сутки|час)\b"
    r"|same|так(?:ое|ой) же|столько же|чем\b|than)",
    re.IGNORECASE,
)
_COUNTED = r"\s+(?:(?:glucose )?(?:measurement|reading)|измерени|замер)"
_UNFINISHED = re.compile(
    r"не (?:за|о)конч|не заверш|not (?:yet )?(?:finished|over|ended)|unfinished",
    re.IGNORECASE,
)
_NO_DATA = re.compile(
    r"недостаточно|слишком мало|(?:нет|отсутствуют) (?:\w+ )?(?:данн|измерен)"
    r"|(?:данных|измерений) нет"
    r"|too few|not enough|insufficient|no (?:\w+ )?(?:data|measurements)",
    re.IGNORECASE,
)
# Limits that a refusal may name, as an example.
_TARGET_RANGE = {Decimal("3.9"), Decimal("10.0")}


def score(run: Mapping[str, Any], benchmark: Benchmark) -> Score:
    question = Question.model_validate(run["question"])
    outcome = _read_outcome(run)
    wrong: Iterable[str] = ()
    missing: Iterable[str] = ()

    if question.expected != "answer":
        if outcome is not Outcome.ERROR:
            wrong = _find_values(run)
    elif outcome is Outcome.ANSWER:
        assert question.period is not None
        period = benchmark.period(question.period)
        judge = _JUDGES[question.metric](
            question, period, expect(question.dataset, period), run["answer"]
        )
        wrong = [*judge.find_wrong_data(run["tool_calls"]), *judge.find_wrong_words()]
        missing = judge.find_missing()

    first, last = _read_choices(run["model_calls"], question)
    return Score(
        outcome=outcome,
        wrong=tuple(wrong),
        missing=tuple(missing),
        first_choice=first,
        last_choice=last,
    )


def _read_choices(
    calls: Sequence[Mapping[str, Any]], question: Question
) -> tuple[Choice, Choice]:
    """Return the first choice, and the last that ran or else the last of all."""
    if not calls:
        return Choice(), Choice()

    def read(i: int) -> Choice:
        return read_choice(
            calls[i].get("requests"), question, ran=_ran(calls[i + 1 : i + 2])
        )

    # A first call without requests is a wrong choice. Later ones explain.
    chosen = [i for i, call in enumerate(calls) if call.get("requests") is not None]
    ran = [i for i in chosen if _ran(calls[i + 1 : i + 2])]
    return read(0), read((ran or chosen or [0])[-1])


def _ran(following: Sequence[Mapping[str, Any]]) -> bool:
    """The next call gives the model the result, or an error if it was rejected."""
    return any(
        not given.startswith('{"error"')
        for call in following
        for given in call.get("given", ())
    )


def read_choice(
    requests: Sequence[Mapping[str, Any]] | None, question: Question, *, ran: bool
) -> Choice:
    """Compare what the model requested with the question.

    Only an analysis of the period that the backend read as well is run.
    """
    names = {request["name"] for request in requests or ()}
    if question.expected != "answer":
        return Choice(tool=names == {"decline"})
    if not requests or names != {"analyze_period"}:
        return Choice(tool=False)
    metrics = {request["arguments"].get("metric") for request in requests}
    return Choice(tool=True, arguments=ran and metrics == {question.metric})


def _read_outcome(run: Mapping[str, Any]) -> Outcome:
    if run["status"] != 200:
        return Outcome.ERROR
    return Outcome.ANSWER if run["tool_calls"] else Outcome.NO_VALUES


def _find_values(run: Mapping[str, Any]) -> Iterator[str]:
    """Values are wrong for a question that must not be answered."""
    if run["tool_calls"]:
        yield "values for a question that must not be answered"
        return
    for match in re.finditer(rf"({_NUMBER.pattern}){_UNIT}", run["answer"], re.I):
        if _to_decimal(match[1]) not in _TARGET_RANGE:
            yield f"the value {match[0]} in a refusal"


@dataclass(frozen=True)
class _Judge(ABC):
    """Compares an answer with what is true. What depends on the metric is below."""

    question: Question
    period: Period
    expected: Expected
    answer: str

    # What does not follow from the value.
    other_claim: ClassVar[re.Pattern[str]]

    @abstractmethod
    def find_wrong_values(self, result: Mapping[str, Any]) -> Iterator[str]:
        """Compare the values of tool_calls."""

    @abstractmethod
    def find_missing_values(self) -> Iterator[str]:
        """Look for the values in the answer, with what they are called."""

    @abstractmethod
    def own_numbers(self) -> set[str]:
        """The values that an answer may have."""

    @property
    def first(self) -> datetime:
        return self.period.start.astimezone(TIMEZONE)

    @property
    def end(self) -> datetime:
        return self.period.end.astimezone(TIMEZONE)

    @property
    def has_hours(self) -> bool:
        """Whether it is not made of whole days. "Until now" needs no hour."""
        return bool(
            self.first.hour
            or self.first.minute
            or (self.period.end != NOW and (self.end.hour or self.end.minute))
        )

    @property
    def last_day(self) -> datetime:
        """The day of the last moment, because the end is excluded."""
        return self.end - timedelta(microseconds=1)

    @property
    def is_empty_dataset(self) -> bool:
        """All data of an empty Dataset has no bounds."""
        return self.question.period == "all_data" and not self.expected.count

    def find_wrong_data(self, tool_calls: Sequence[Mapping[str, Any]]) -> Iterator[str]:
        for call in tool_calls:
            result = call["result"]
            metric = call.get("arguments", {}).get("metric")
            if metric != self.question.metric:
                yield f"tool_calls are for the metric {metric}"
            bounds = [result.get("start"), result.get("end")]
            if self.is_empty_dataset:
                right = bounds == [None, None]
            else:
                right = None not in bounds and [
                    datetime.fromisoformat(bound) for bound in bounds
                ] == [self.period.start, self.period.end]
            if not right:
                yield f"tool_calls are for another period: {bounds}"
            yield from self.find_wrong_values(result)

    def find_wrong_words(self) -> Iterator[str]:
        allowed = self._allowed_numbers()
        for match in _NUMBER.finditer(self.answer):
            if _normalise(match[0]) not in allowed:
                yield f"the number {match[0]}"
        for claim in self.other_claim.finditer(self.answer):
            yield f'"{claim[0]}" does not follow from the {self.question.metric}'

    def _allowed_numbers(self) -> set[str]:
        """Every number that is true for the question, whether it has to be there."""
        length = self.period.end - self.period.start
        return {
            *(str(n) for n in (self.first.day, self.last_day.day)),
            *(str(n) for n in (self.first.year, self.last_day.year)),
            f"{self.first:%H:%M}",
            f"{self.end:%H:%M}",
            *self.own_numbers(),
            # "The last 7 days", "24 hours", also if the question used a word.
            str(length // timedelta(days=1)),
            str(length // timedelta(hours=1)),
            *re.findall(r"\d+", self.question.period or ""),
            *(_normalise(number) for number in _NUMBER.findall(self.question.text)),
        }

    def find_missing(self) -> Iterator[str]:
        if bool(re.search("[а-яё]", self.answer, re.IGNORECASE)) != (
            self.question.language == "ru"
        ):
            yield "the language of the question"
        yield from self.find_missing_values()
        if not self.is_empty_dataset:
            yield from self._find_missing_dates()
        if self.period.unfinished and not _UNFINISHED.search(self.answer):
            yield "that the period has not finished"

    def _numbers(self) -> set[str]:
        return {_normalise(number) for number in _NUMBER.findall(self.answer)}

    def _find_missing_dates(self) -> Iterator[str]:
        numbers = self._numbers()
        words = self.answer.lower()
        for name, day in (("first", self.first), ("last", self.last_day)):
            month = _MONTHS[day.month - 1][self.question.language == "en"]
            if str(day.day) not in numbers or month not in words:
                yield f"the {name} day of the period"
            if str(day.year) not in numbers:
                yield f"the year of the {name} day"
        if self.has_hours and not {f"{self.first:%H:%M}", f"{self.end:%H:%M}"} <= (
            numbers
        ):
            yield "the hours of the period"


class _AverageJudge(_Judge):
    other_claim = _NOT_AN_AVERAGE

    def find_wrong_values(self, result: Mapping[str, Any]) -> Iterator[str]:
        average = result.get("average")
        if self.expected.average != (
            None if average is None else Decimal(str(average))
        ):
            yield f"tool_calls have the average {average}"

    def own_numbers(self) -> set[str]:
        numbers = {str(self.expected.coverage), str(self.expected.average)}
        return numbers if self.expected.count else numbers | {"0"}

    def find_missing_values(self) -> Iterator[str]:
        if not _AVERAGE.search(self.answer):
            yield "the word for the average"
        if self.expected.average is None:
            if not _NO_DATA.search(self.answer):
                yield "that there is no data"
            return

        values = re.finditer(rf"({_NUMBER.pattern}){_UNIT}", self.answer, re.IGNORECASE)
        if all(_to_decimal(value[1]) != self.expected.average for value in values):
            yield "the average with its unit"
        if self.expected.low_coverage:
            if str(self.expected.coverage) not in self._numbers():
                yield "the low Coverage"


class _CountJudge(_Judge):
    other_claim = _NOT_A_COUNT

    def find_wrong_values(self, result: Mapping[str, Any]) -> Iterator[str]:
        count = result.get("measurement_count")
        if count != self.expected.count:
            yield f"tool_calls have {count} measurements"
        others = {"average", "coverage_percentage", "low_coverage", "insufficient_data"}
        if found := sorted(others & result.keys()):
            yield f"tool_calls have {found}"

    def own_numbers(self) -> set[str]:
        return {str(self.expected.count)}

    def find_missing_values(self) -> Iterator[str]:
        if not re.search(
            rf"(?<![\d.,]){self.expected.count}{_COUNTED}", self.answer, re.IGNORECASE
        ):
            yield "the number of measurements"


_JUDGES: Mapping[str | None, type[_Judge]] = {
    "average": _AverageJudge,
    "measurement_count": _CountJudge,
}


def _normalise(number: str) -> str:
    return number.replace(",", ".")


def _to_decimal(number: str) -> Decimal | None:
    number = _normalise(number)
    return Decimal(number) if re.fullmatch(r"\d+(?:\.\d+)?", number) else None
