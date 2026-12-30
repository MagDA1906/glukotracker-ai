"""The results as facts: the model gets their meaning, the backend inserts the values.

The model writes a reference such as {p1_mean} where a value belongs. So it cannot
change a value, and what it says about one can be checked by the reference.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any

from app.services.assistant.periods import (
    AllData,
    CurrentOrPrevious,
    LastDays,
    LastHours,
    LastMonths,
    LastWeeks,
    Month,
    Period,
)
from app.services.assistant.tools import (
    DataRangeRequest,
    StatisticsRequest,
    TimeInRangeRequest,
    ValidRequest,
)
from app.services.assistant.values import RangePart, RangeUnit, Statistic
from app.services.assistant.vocabulary import ENGLISH_MONTHS, RUSSIAN_MONTHS_OF_DATES

type Measure = Statistic | RangePart


class FactKind(Enum):
    PERIOD = "period"
    LIMITS = "limits"
    VALUE = "value"
    DIFFERENCE = "difference"
    COVERAGE = "coverage"
    TOO_FEW = "too few"
    DATA_RANGE = "data range"


@dataclass(frozen=True)
class Fact:
    """Something the backend states. Every fact of a question has to be used."""

    # Without the braces.
    reference: str
    kind: FactKind
    # For the model: never a value or a date.
    meaning: str
    # For the User, in place of the reference.
    text: str
    # The number of the period it is about, from 1.
    period: int | None = None
    # The period that a difference compares it with.
    other: int | None = None
    measure: Measure | None = None
    unit: RangeUnit | None = None


type Facts = Mapping[str, Fact]
# What ran, with the result that the client gets.
type Run = tuple[ValidRequest, Mapping[str, Any]]

# For the model, in facts and in corrections.
MEANINGS: dict[Measure, str] = {
    Statistic.MEAN: "the average glucose",
    Statistic.MINIMUM: "the minimum glucose",
    Statistic.MAXIMUM: "the maximum glucose",
    Statistic.MEASUREMENT_COUNT: "the number of measurements",
    RangePart.IN_RANGE: "the time in the target range",
    RangePart.BELOW_RANGE: "the time below the target range",
    RangePart.ABOVE_RANGE: "the time above the target range",
}
# One, two to four, and more.
_RUSSIAN_UNITS = {
    "last_hours": ("час", "часа", "часов"),
    "last_days": ("день", "дня", "дней"),
    "last_weeks": ("неделю", "недели", "недель"),
    "last_months": ("месяц", "месяца", "месяцев"),
}
_CountedBack = LastHours | LastDays | LastWeeks | LastMonths


def build_facts(
    runs: Sequence[Run], *, periods: Sequence[Period], russian: bool
) -> dict[str, Fact]:
    """Give the facts of these runs, and what must be said together with them."""
    wording = _Wording(russian)
    facts: list[Fact] = []
    for request, result in runs:
        if isinstance(request, DataRangeRequest):
            facts.append(_data_range(result, wording))
            continue

        number = periods.index(request.requested.period) + 1
        facts += _of_period(request, result, number, wording)

    facts += _differences(runs, periods, wording)
    return {fact.reference: fact for fact in facts}


def describe_facts(facts: Facts) -> dict[str, Any]:
    """Give what the model sees of them."""
    return {
        "facts": [
            {"reference": f"{{{fact.reference}}}", "meaning": fact.meaning}
            for fact in facts.values()
        ],
        # The model left out the limits and the Coverage when only told to use all.
        "the_answer_must_have": " ".join(f"{{{name}}}" for name in facts),
    }


def _of_period(
    request: StatisticsRequest | TimeInRangeRequest,
    result: Mapping[str, Any],
    number: int,
    wording: "_Wording",
) -> Iterable[Fact]:
    period = request.requested.period
    name = _name_for_model(period)
    if result["first_day"] is not None:
        yield Fact(
            f"p{number}",
            FactKind.PERIOD,
            _mean_period(period, number, request.requested.unfinished, wording.russian),
            wording.period(period, result, unfinished=request.requested.unfinished),
            period=number,
        )

    if "insufficient_data" in result:
        yield Fact(
            f"p{number}_too_few",
            FactKind.TOO_FEW,
            f"the number of measurements in {name}, and that they are too few to"
            " calculate anything. There is no other value for this period",
            wording.too_few(result["measurement_count"]),
            period=number,
        )
        return

    if isinstance(request, StatisticsRequest):
        for value in request.values:
            yield Fact(
                f"p{number}_{value}",
                FactKind.VALUE,
                f"{MEANINGS[value]} in {name}"
                + (
                    ". It has the word for them already"
                    if value is Statistic.MEASUREMENT_COUNT
                    else ""
                ),
                wording.statistic(value, result[value]),
                period=number,
                measure=value,
            )
        return

    yield Fact(
        "limits",
        FactKind.LIMITS,
        "the limits of the target range, also if the question names them. Write it in"
        " round brackets directly after the words for the target range",
        wording.limits(result["lower_bound"], result["upper_bound"]),
    )
    for part in request.parts:
        for unit in request.units:
            is_share = unit is RangeUnit.PERCENTAGE
            yield Fact(
                f"p{number}_{part}_{unit}",
                FactKind.VALUE,
                f"{MEANINGS[part]} in {name}, "
                + (
                    "as a percentage of the time that has data"
                    if is_share
                    else "in hours and minutes, together with the time that has data"
                ),
                wording.percentage(result[f"{part}_percentage"])
                if is_share
                else wording.duration(
                    result[f"{part}_duration"], result["covered_duration"]
                ),
                period=number,
                measure=part,
                unit=unit,
            )
    if result["low_coverage"]:
        yield Fact(
            f"p{number}_coverage",
            FactKind.COVERAGE,
            f"the share of {name} that the data covers. It is low, so the answer needs"
            " a sentence that the data covers only this share",
            wording.percentage(result["coverage_percentage"]),
            period=number,
        )


def _differences(
    runs: Sequence[Run], periods: Sequence[Period], wording: "_Wording"
) -> Iterable[Fact]:
    """Compare the first period with the second, if there are exactly two.

    The later result has the difference, already calculated from exact values.
    """
    if len(periods) != 2:
        return

    first, second = map(_name_for_model, periods)
    for request, result in runs:
        if (
            isinstance(request, DataRangeRequest)
            or request.requested.period != periods[1]
        ):
            continue

        for comparison in result.get("compared_with", ()):
            for measure, field in _compared_fields(request):
                difference = comparison[field]["difference"]
                higher_in = comparison[field]["higher_in"]
                # The other one is described by its days as well.
                is_higher = higher_in is not None and any(
                    higher_in[bound] != result[bound] for bound in ("start", "end")
                )
                direction = (
                    "higher" if is_higher else "lower" if difference else "the same"
                )
                than, reference = (
                    ("чем" if wording.russian else "than", f"p1_{measure}_than_p2")
                    if difference
                    else (
                        "сколько" if wording.russian else "as",
                        f"p1_{measure}_same_as_p2",
                    )
                )
                yield Fact(
                    reference,
                    FactKind.DIFFERENCE,
                    f"{MEANINGS[measure]} in {first} is {direction}"
                    f" {'than' if difference else 'as'} in {second}. It has the amount"
                    " and the word for the direction already, so write only"
                    f' "{than}" and the name of {second} after it',
                    wording.difference(
                        difference,
                        is_higher=is_higher,
                        is_share=isinstance(measure, RangePart),
                    ),
                    period=1,
                    other=2,
                    measure=measure,
                )


def _compared_fields(
    request: StatisticsRequest | TimeInRangeRequest,
) -> list[tuple[Measure, str]]:
    """Durations and numbers of measurements depend on how long a period is."""
    if isinstance(request, StatisticsRequest):
        return [
            (value, value.value)
            for value in request.values
            if value is not Statistic.MEASUREMENT_COUNT
        ]
    if RangeUnit.PERCENTAGE not in request.units:
        return []
    return [(part, f"{part}_percentage") for part in request.parts]


def _data_range(result: Mapping[str, Any], wording: "_Wording") -> Fact:
    first, last = result["first_measurement_at"], result["last_measurement_at"]
    if first is None or last is None:
        return Fact(
            "no_data",
            FactKind.DATA_RANGE,
            "says that the dataset has no measurements. Write it as a sentence of its"
            " own that begins with the words for your data and a colon",
            wording.choose("измерений нет", "there are no measurements"),
        )

    return Fact(
        "data_range",
        FactKind.DATA_RANGE,
        "the time that the data covers, from the first to the last measurement. It has"
        " the words for from and to already",
        wording.moments(datetime.fromisoformat(first), datetime.fromisoformat(last)),
    )


def is_named_by_reference(period: Period) -> bool:
    """Tell whether its name has a number, which only the backend may write."""
    return not isinstance(period, AllData | CurrentOrPrevious | Month)


def name_by_reference(number: int, *, russian: bool) -> str:
    return f"{'за' if russian else 'for'} {{p{number}}}"


def _mean_period(period: Period, number: int, unfinished: bool, russian: bool) -> str:
    unfinished_too = (
        ". It also says that the period has not finished yet" if unfinished else ""
    )
    if is_named_by_reference(period):
        example = name_by_reference(number, russian=russian)
        return (
            f"{_name_for_model(period)}, with everything that names it. Write it"
            f' instead of the name of the period: "{example}"{unfinished_too}'
        )

    return (
        f"the exact dates of {_name_for_model(period)}. Write it in round brackets"
        " directly after the name of the period in words"
        f"{unfinished_too}"
    )


def _name_for_model(period: Period) -> str:
    """Name it without a number, because the model repeats what it reads."""
    match period:
        case AllData():
            return "all data"
        case Month(month=month):
            return ENGLISH_MONTHS[month - 1]
        case CurrentOrPrevious(period=name):
            return name.replace("_", " ")
        case LastHours() | LastDays() | LastWeeks() | LastMonths():
            return f"the {period.period.replace('_', ' ')} until now"
        case _:
            return "the period with the dates of the question"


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

    def limits(self, lower: float, upper: float) -> str:
        return f"{self.number(lower)}–{self.glucose(upper)}"

    def statistic(self, value: Statistic, result: float) -> str:
        if value is Statistic.MEASUREMENT_COUNT:
            return self._measurements(int(result))
        return self.glucose(result)

    def duration(self, value: str, covered: str) -> str:
        """Never without the covered time: alone it says little about the period."""
        if self.russian:
            return f"{_in_russian(value)} из {_in_russian(covered)} с данными"
        return f"{value} out of {covered} with data"

    def difference(self, value: float, *, is_higher: bool, is_share: bool) -> str:
        unit = (
            self.choose("п. п.", "percentage points")
            if is_share
            else self.choose("ммоль/л", "mmol/L")
        )
        if not value:
            return self.choose(
                f"столько же (разница меньше 0,1 {unit})",
                f"the same (the difference is below 0.1 {unit})",
            )
        if self.russian:
            direction = "больше" if is_higher else "меньше"
            return f"на {self.number(value)} {unit} {direction}"
        return f"{value} {unit} {'higher' if is_higher else 'lower'}"

    def too_few(self, count: int) -> str:
        return self._measurements(count) + self.choose(
            " – слишком мало для расчёта", ", too few to calculate anything"
        )

    def _measurements(self, count: int) -> str:
        if self.russian:
            forms = ("измерение", "измерения", "измерений")
            return f"{count} {_plural(count, forms)}"
        return f"{count} measurement{'' if count == 1 else 's'}"

    def period(
        self, period: Period, result: Mapping[str, Any], *, unfinished: bool
    ) -> str:
        if isinstance(period, _CountedBack):
            # Not whole days: it is counted back from now.
            start, end = map(datetime.fromisoformat, (result["start"], result["end"]))
            return f"{self._counted_back(period)} {self.moments(start, end)}"

        first, last = map(date.fromisoformat, (result["first_day"], result["last_day"]))
        return self.days(first, last) + (
            self.choose(
                ", период ещё не закончился", ", the period has not finished yet"
            )
            if unfinished
            else ""
        )

    def _counted_back(self, period: _CountedBack) -> str:
        n = period.n
        if not self.russian:
            unit = period.period.removeprefix("last_")
            return f"the last {unit[:-1] if n == 1 else f'{n} {unit}'}"

        forms = _RUSSIAN_UNITS[period.period]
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


def _in_russian(duration: str) -> str:
    return duration.replace("h", "ч").replace("min", "мин")


def _plural(number: int, forms: tuple[str, str, str]) -> str:
    one, few, many = forms
    if number % 100 in range(11, 15):
        return many
    if number % 10 == 1:
        return one
    return few if number % 10 in (2, 3, 4) else many
