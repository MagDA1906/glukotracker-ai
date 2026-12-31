"""The result as facts: the model gets their meaning, the backend inserts the values.

The model writes a reference such as {average} where a value belongs. So it cannot
change a value, and what it says about one can be checked by the reference.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from app.services.assistant.periods import (
    AllData,
    CurrentOrPrevious,
    Month,
    Night,
    PastDays,
    PastHours,
    PastMonths,
    PastWeeks,
    Period,
)
from app.services.assistant.vocabulary import (
    ENGLISH_MONTHS,
    RUSSIAN_MONTHS_OF_DATES,
    RUSSIAN_MONTHS_OF_PLACE,
)


class FactKind(StrEnum):
    """The value is the reference, without the braces."""

    PERIOD = "period"
    AVERAGE = "average"
    MEASUREMENT_COUNT = "measurement_count"
    COVERAGE = "coverage"
    TOO_FEW = "too_few"


@dataclass(frozen=True)
class Fact:
    """Something the backend states. Every fact of a question has to be used."""

    kind: FactKind
    # For the model: never a value or a date.
    meaning: str
    # For the User, in place of the reference.
    text: str


type Facts = Mapping[str, Fact]

# In Russian and in English, as they are used in a sentence.
_NAMES = {
    "all_data": ("за всё время", "for all your data"),
    "today": ("сегодня", "today"),
    "yesterday": ("вчера", "yesterday"),
    "this_week": ("на этой неделе", "this week"),
    "last_week": ("на прошлой неделе", "last week"),
    "this_month": ("в этом месяце", "this month"),
    "last_month": ("в прошлом месяце", "last month"),
    "this_year": ("в этом году", "this year"),
    "last_year": ("в прошлом году", "last year"),
    "night": ("прошлой ночью", "last night"),
}
# One, two to four, and more.
_RUSSIAN_UNITS = {
    "past_hours": ("час", "часа", "часов"),
    "past_days": ("день", "дня", "дней"),
    "past_weeks": ("неделю", "недели", "недель"),
    "past_months": ("месяц", "месяца", "месяцев"),
}
_CountedBack = PastHours | PastDays | PastWeeks | PastMonths


def build_facts(
    result: Mapping[str, Any], *, period: Period, unfinished: bool, russian: bool
) -> dict[str, Fact]:
    facts = _build(result, period, unfinished, _Wording(russian))
    return {fact.kind.value: fact for fact in facts}


def describe_facts(facts: Facts) -> dict[str, Any]:
    """Give what the model sees of them."""
    return {
        "facts": [
            {"reference": f"{{{name}}}", "meaning": fact.meaning}
            for name, fact in facts.items()
        ],
        # The model left out the Coverage when only told to use all.
        "the_answer_must_have": " ".join(f"{{{name}}}" for name in facts),
    }


def _build(
    result: Mapping[str, Any], period: Period, unfinished: bool, wording: "_Wording"
) -> Iterable[Fact]:
    if result["first_day"] is not None:
        yield Fact(
            FactKind.PERIOD,
            _mean_period(period, unfinished, wording.russian),
            wording.period(period, result, unfinished=unfinished),
        )

    if "insufficient_data" in result:
        yield Fact(
            FactKind.TOO_FEW,
            "the number of measurements in the period, with the word measurements."
            " They are too few to calculate the average, and the answer has to say so."
            " There is no other value",
            wording.count(result["measurement_count"]),
        )
        return

    if "average" not in result:
        you_have = wording.choose("у вас", "you have")
        yield Fact(
            FactKind.MEASUREMENT_COUNT,
            "how many measurements there are in the period, with the word"
            f' measurements. Write it only such as "{you_have}'
            f' {{{FactKind.MEASUREMENT_COUNT}}}", without another word for them',
            wording.count(result["measurement_count"]),
        )
        return

    yield Fact(
        FactKind.AVERAGE,
        "the average glucose in the period, with its unit",
        wording.glucose(result["average"]),
    )
    if result["low_coverage"]:
        yield Fact(
            FactKind.COVERAGE,
            "the share of the period that the data covers, with the percent sign. It"
            " is low, so the answer needs a sentence that the data covers only this"
            " share of the period",
            wording.percentage(result["coverage_percentage"]),
        )


def is_named_by_reference(period: Period) -> bool:
    """Tell whether its name has a number, which only the backend may write."""
    if isinstance(period, Night):
        return period.day is not None
    return not isinstance(period, AllData | CurrentOrPrevious | Month)


def name_by_reference(*, russian: bool) -> str:
    return f"{'за' if russian else 'for'} {{period}}"


def _mean_period(period: Period, unfinished: bool, russian: bool) -> str:
    unfinished_too = (
        ". It also says that the period has not finished yet" if unfinished else ""
    )
    if is_named_by_reference(period):
        return (
            "the period, with everything that names it. Write it instead of the name of"
            f' the period, only as "{name_by_reference(russian=russian)}"'
            f"{unfinished_too}"
        )

    return (
        "the exact dates of the period. Write it in round brackets directly after the"
        f' name of the period: "{_name(period, russian)} ({{period}})"{unfinished_too}'
    )


def _name(period: Period, russian: bool) -> str:
    if isinstance(period, Month):
        if russian:
            return f"в {RUSSIAN_MONTHS_OF_PLACE[period.month - 1]}"
        return f"in {ENGLISH_MONTHS[period.month - 1]}"
    return _NAMES[period.kind][0 if russian else 1]


@dataclass(frozen=True)
class _Wording:
    """Words the values in Russian or in English."""

    russian: bool

    def choose(self, russian: str, english: str) -> str:
        return russian if self.russian else english

    def number(self, value: float) -> str:
        text = str(value)
        return text.replace(".", ",") if self.russian else text

    def percentage(self, value: float) -> str:
        return f"{self.number(value)}%"

    def glucose(self, value: float) -> str:
        return f"{self.number(value)} {self.choose('ммоль/л', 'mmol/L')}"

    def count(self, count: int) -> str:
        if self.russian:
            forms = ("измерение", "измерения", "измерений")
            return f"{count} {_plural(count, forms)}"
        return f"{count} {'measurement' if count == 1 else 'measurements'}"

    def period(
        self, period: Period, result: Mapping[str, Any], *, unfinished: bool
    ) -> str:
        if isinstance(period, _CountedBack | Night):
            # Not whole days.
            text = self.moments(
                datetime.fromisoformat(result["start"]),
                datetime.fromisoformat(result["end"]),
            )
            if isinstance(period, _CountedBack):
                text = f"{self._counted_back(period)} {text}"
            elif is_named_by_reference(period):
                text = f"{self.choose('ночь', 'the night')} {text}"
        else:
            text = self.days(
                *map(date.fromisoformat, (result["first_day"], result["last_day"]))
            )

        if unfinished:
            text += self.choose(
                ", период ещё не закончился", ", the period has not finished yet"
            )
        return text

    def _counted_back(self, period: _CountedBack) -> str:
        n = period.n
        if not self.russian:
            unit = period.kind.removeprefix("past_")
            return f"the last {unit[:-1] if n == 1 else f'{n} {unit}'}"

        forms = _RUSSIAN_UNITS[period.kind]
        if n == 1:
            return f"{'последнюю' if forms[0] == 'неделю' else 'последний'} {forms[0]}"
        return f"последние {n} {_plural(n, forms)}"

    def days(self, first: date, last: date) -> str:
        """Both are included. What they share is said once."""
        if first == last:
            return self._day(last)
        if (first.year, first.month) == (last.year, last.month):
            return f"{first.day}–{self._day(last)}"
        return (
            f"{self._day(first, with_year=first.year != last.year)} – {self._day(last)}"
        )

    def _day(self, day: date, *, with_year: bool = True) -> str:
        months = RUSSIAN_MONTHS_OF_DATES if self.russian else ENGLISH_MONTHS
        text = f"{day.day} {months[day.month - 1]}"
        if with_year:
            text += f" {day.year}{self.choose(' года', '')}"
        return text

    def moments(self, first: datetime, last: datetime) -> str:
        start, end = f"{first:%H:%M}", f"{last:%H:%M}"
        if first.date() == last.date():
            return self.choose(
                f"с {start} до {end} {self._day(last)}",
                f"from {start} to {end} on {self._day(last)}",
            )

        first_day = self._day(first, with_year=first.year != last.year)
        return self.choose(
            f"с {start} {first_day} до {end} {self._day(last)}",
            f"from {start} on {first_day} to {end} on {self._day(last)}",
        )


def _plural(number: int, forms: tuple[str, str, str]) -> str:
    one, few, many = forms
    if number % 100 in range(11, 15):
        return many
    if number % 10 == 1:
        return one
    return few if number % 10 in (2, 3, 4) else many
