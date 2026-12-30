"""Checks what the model wrote about the facts, and puts their values into it.

Eight rules, the same as in docs/adr/0005. The first four are exact, because the model
never writes a value, a number or a date itself. The others look for known words: an
unusual wording can still pass, so every one that is found belongs in the tests.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import Enum

from pydantic import TypeAdapter, ValidationError

from app.services.assistant.facts import (
    Fact,
    FactKind,
    Facts,
    is_named_by_reference,
    name_by_reference,
)
from app.services.assistant.periods import (
    AllData,
    Dates,
    LastDays,
    LastHours,
    LastWeeks,
    Month,
    Period,
    WholeYear,
)
from app.services.assistant.values import RangePart, RangeUnit, Statistic
from app.services.assistant.vocabulary import PERIODS, PhraseError
from app.services.assistant.wordings import (
    AFTER_VALUE,
    ALL_DATA,
    ALL_THE_TIME,
    AMOUNTS,
    BARE_SIDE,
    BEFORE_DATES,
    BEFORE_PERIOD,
    CALLED_LIMITS,
    CLAIMS,
    COMPARED_NEXT,
    COVERED_PERIOD,
    CYRILLIC,
    DIRECTIONS,
    FORMATTING,
    LABEL,
    LABEL_NAMES,
    LATIN,
    LETTER,
    LIMITS_MARK,
    NEGATIONS,
    NUMBER_WORDS,
    OF_PERIOD,
    OF_THE_TIME,
    OTHER_TIMES,
    PERIOD_MARK,
    PUNCTUATION,
    REFERENCE,
    REPEATED_LIMIT,
    REPEATED_UNIT,
    RUSSIAN_CALENDAR,
    RUSSIAN_MONTHS,
    SAYS_DATA,
    SENTENCE,
    SHARE_OF_PERIOD,
    SHORT_VERBS,
    THAN,
    UNIT_AFTER_VALUE,
    UNIT_NAMES,
    UNIT_SIGNS,
    VERB_NEXT,
    WITH_PREPOSITION,
    YES_OR_NO,
)

_PERIOD_ADAPTER: TypeAdapter[Period] = TypeAdapter(Period)


class Rule(Enum):
    """What an answer can break. The names are logged."""

    REFERENCES = "references"
    NUMBERS = "numbers"
    NAMES = "names"
    PERIODS = "periods"
    COMPARISONS = "comparisons"
    SHARES = "shares"
    CLAIMS = "claims"
    LANGUAGE = "language"


@dataclass
class Violations:
    """The broken rules, with what to tell the model about each of them."""

    found: dict[Rule, list[str]] = field(default_factory=dict)

    def add(self, rule: Rule, message: str) -> None:
        messages = self.found.setdefault(rule, [])
        if message not in messages:
            messages.append(message)

    def __bool__(self) -> bool:
        return bool(self.found)

    @property
    def names(self) -> str:
        return ",".join(rule.value for rule in Rule if rule in self.found)

    @property
    def messages(self) -> list[str]:
        return [message for rule in Rule for message in self.found.get(rule, ())]


@dataclass(frozen=True)
class _Mark:
    """A name or the dates of a period in the text."""

    start: int
    end: int
    # Empty for a period that the question does not have.
    numbers: frozenset[int]
    is_reference: bool = False


@dataclass(frozen=True)
class _Use:
    """A reference in the text."""

    start: int
    end: int
    fact: Fact


def clean(text: str, facts: Facts, *, periods: Sequence[Period], russian: bool) -> str:
    """Leave out formatting, and what the model repeats although a reference has it.

    That is a unit after a value, and the name of a period such as "the last 7 days"
    before its reference. The model wrote both even after it was told not to. They are
    left out only if they are the same, so nothing else can be meant.
    """

    def without_unit(match: re.Match[str]) -> str:
        fact = facts.get(match["name"])
        unit = match["unit"].strip()
        repeats = fact is not None and (
            fact.text.endswith(unit)
            # In another form of the word: "8640 измерений измерения".
            or (fact.measure is Statistic.MEASUREMENT_COUNT and unit[0] in "иm")
        )
        return f"{{{match['name']}}}" if repeats else match[0]

    text = REPEATED_UNIT.sub(without_unit, FORMATTING.sub("", text))
    for number, period in enumerate(periods, start=1):
        if is_named_by_reference(period):
            text = _leave_out_name(text, number, period, russian=russian)
    return text.strip()


def _leave_out_name(text: str, number: int, period: Period, *, russian: bool) -> str:
    """Write "in {p1}" for "in the last 7 days ({p1})"."""
    reference = f"{{p{number}}}"
    folded = _fold(text)
    parts = []
    position = 0
    for match in re.finditer(rf" \({re.escape(reference)}\)", text):
        for word in re.finditer(r"(?<!\w)\w", folded[position : match.start()]):
            start = position + word.start()
            found = _match_name(folded, start)
            if (
                found is None
                or found[1] != match.start()
                or found[0] is None
                or not _is_same(found[0], period)
            ):
                continue

            preposition = WITH_PREPOSITION.match(folded, start)
            if not isinstance(period, Dates | WholeYear):
                name = f"{preposition[0] if preposition else ''}{reference}"
            else:
                # "From 5 to 12 November" has words that do not fit the dates.
                name = name_by_reference(number, russian=russian)
                if text[start].isupper():
                    name = name.capitalize()
            parts += [text[position:start], name]
            position = match.end()
            break

    return "".join([*parts, text[position:]])


def insert_values(text: str, facts: Facts) -> str:
    """Put the values in place of their references. The text has to be checked."""
    return REFERENCE.sub(lambda match: facts[match[1]].text, text)


def find_violations(
    text: str, facts: Facts, *, periods: Sequence[Period], russian: bool
) -> Violations:
    """Return what is wrong with a text that is clean."""
    return _Check(text, facts, periods, russian).run()


class _Check:
    def __init__(
        self, text: str, facts: Facts, periods: Sequence[Period], russian: bool
    ) -> None:
        self.text = _normalise(text)
        self.facts = facts
        self.periods = periods
        self.russian = russian
        self.violations = Violations()
        self.uses = [
            _Use(match.start(), match.end(), facts[match[1]])
            for match in REFERENCE.finditer(self.text)
            if match[1] in facts
        ]
        # Everything below has the same length, so that positions stay the same.
        self.own_words = REFERENCE.sub(_blank, self.text)
        self._leave_out_periods_of_coverage()
        self.names = self._find_names()
        self.marks = self._find_marks()
        self.sentences = [
            (match.start(), match.end()) for match in SENTENCE.finditer(self.own_words)
        ]
        self.labels = list(LABEL.finditer(self._with_limits_marked()))
        self.without_names = _blank_spans(self.own_words, self.names)

    def run(self) -> Violations:
        self._check_references()
        self._check_numbers()
        self._check_names_of_values()
        self._check_periods()
        self._check_comparisons()
        self._check_shares()
        self._check_claims()
        self._check_language()
        return self.violations

    # 1. Every reference is one of the question, and each of them is used.
    def _check_references(self) -> None:
        found = [match[1] for match in REFERENCE.finditer(self.text)]
        if any(reference not in self.facts for reference in found) or re.search(
            r"[{}\[\]<>_]", self.own_words
        ):
            self._add(
                Rule.REFERENCES,
                "Only the references that you were given can be used, each written"
                " exactly as given, in braces",
            )
        if missing := [name for name in self.facts if name not in found]:
            self._add(Rule.REFERENCES, f"These are missing: {_list(missing)}")

    # 2. Only the backend states numbers.
    def _check_numbers(self) -> None:
        if any(character.isnumeric() for character in self.own_words) or (
            NUMBER_WORDS.search(self.own_words)
        ):
            self._add(
                Rule.NUMBERS,
                "Write no number yourself, neither in digits nor in words, also not in"
                " the name of a period",
            )
            if "limits" in self.facts and REPEATED_LIMIT.search(self.own_words):
                self._add(
                    Rule.NUMBERS,
                    "Never repeat a limit of the question: call it the target range and"
                    " write {limits} after it",
                )
            for number, period in enumerate(self.periods, start=1):
                if is_named_by_reference(period):
                    name = name_by_reference(number, russian=self.russian)
                    self._add(Rule.NUMBERS, f'Call the period p{number} only "{name}"')
        if UNIT_SIGNS.search(self.own_words) or any(
            UNIT_AFTER_VALUE.match(self.own_words, use.end)
            for use in self.uses
            if use.fact.kind in (FactKind.VALUE, FactKind.DIFFERENCE, FactKind.COVERAGE)
        ):
            self._add(
                Rule.NUMBERS,
                "Write no unit and no percent sign: the references have them already",
            )

    # 3. Each value is called what it is, and dates and limits have their place.
    def _check_names_of_values(self) -> None:
        was = "было" if self.russian else "was"
        for use in self._find_values_with_other_names():
            self._add(
                Rule.NAMES,
                f"{_quote(use)}: say directly before it that it is"
                f" {_describe(use.fact)}",
            )
        for use in self.uses:
            if use.fact.kind in _LABELED and self._stands_for_a_period(use):
                self._add(
                    Rule.NAMES,
                    f"{_quote(use)}: it is no date. Never write it in brackets or"
                    f' directly after the name of a period, but such as "{was}'
                    f' {_quote(use)}"',
                )
            match use.fact.kind:
                case FactKind.DATA_RANGE:
                    if not SAYS_DATA.search(self.own_words, *self._sentence_of(use)):
                        self._add(
                            Rule.NAMES, f"{_quote(use)}: say that it is about data"
                        )
                case FactKind.LIMITS:
                    if not CALLED_LIMITS.search(self._between_uses(use)):
                        self._add(
                            Rule.NAMES,
                            f"{_quote(use)}: write it directly after the words for the"
                            " target range",
                        )
                case FactKind.PERIOD:
                    if not self._has_its_place(use):
                        self._add(
                            Rule.NAMES,
                            f"{_quote(use)}: write it only directly after the name of"
                            " its own period",
                        )

    def _find_values_with_other_names(self) -> list[_Use]:
        """Find the values that are not called what they are."""
        found = []
        # Each word names one value only.
        used: set[int] = set()
        # What the value before was called. "This" and "that" refer to it.
        earlier: object = None
        values = [use for use in self.uses if use.fact.kind in _LABELED]
        for index, use in enumerate(values):
            start, end = self._sentence_of(use)
            if index:
                start = max(start, values[index - 1].end)
            if index + 1 < len(values):
                end = min(end, values[index + 1].start)
            label = self._find_label(use, start, end, used, earlier)
            if label is None:
                found.append(use)
            else:
                used.add(label)
            earlier = _what_to_call(use.fact)

        return found

    def _find_label(
        self, use: _Use, start: int, end: int, used: set[int], earlier: object
    ) -> int | None:
        """Return where it is called what it is, or -1 if it needs no name here."""
        own = _what_to_call(use.fact)
        before = [m for m in self.labels if start <= m.start() and m.end() <= use.start]
        if not before and own in (earlier, Statistic.MEASUREMENT_COUNT):
            return -1

        after = [m for m in self.labels if use.end <= m.start() and m.end() <= end]
        candidates = before[-1:]
        if after and self._matches(AFTER_VALUE, use.end, after[0].start()):
            candidates.append(after[0])
        return next(
            (
                label.start()
                for label in candidates
                if _name_of(label) == own and label.start() not in used
            ),
            None,
        )

    def _stands_for_a_period(self, use: _Use) -> bool:
        """Tell whether the value stands where a period or its dates belong."""
        is_glucose = use.fact.kind is FactKind.VALUE and use.fact.unit is None
        return (
            is_glucose and BEFORE_PERIOD.search(self._between_uses(use)) is not None
        ) or any(
            name.end <= use.start and self.text[name.end : use.start].strip() == "("
            for name in self.names
        )

    def _has_its_place(self, use: _Use) -> bool:
        """Tell whether the dates stand where the name of their period belongs."""
        if OF_THE_TIME.match(self.own_words, use.end):
            return False

        for name in self.names:
            if name.end <= use.start and not self.text[name.end : use.start].strip(
                PUNCTUATION
            ):
                return use.fact.period in name.numbers
            if (
                name.start >= use.end
                and self.text[use.end : name.start].strip() == "("
                and use.fact.period not in name.numbers
            ):
                return False

        gap = self._between_uses(use).strip(PUNCTUATION)
        if gap:
            return any(m.end() == len(gap) for m in BEFORE_DATES.finditer(gap))
        start, _ = self._sentence_of(use)
        begins = not self.text[start : use.start].strip(PUNCTUATION)
        return begins and not VERB_NEXT.match(self.own_words, use.end)

    def _matches(self, pattern: str, start: int, end: int) -> bool:
        return (
            re.fullmatch(pattern, self.text[start:end], re.IGNORECASE) is not None
            if start <= end
            else False
        )

    # 4. Every period is one of the question, and each value stands after its own.
    def _check_periods(self) -> None:
        if any(not name.numbers for name in self.names) or OTHER_TIMES.search(
            self.without_names
        ):
            self._add(
                Rule.PERIODS,
                "Name no time and no period that the question does not have, and call"
                " a period as the question does",
            )
        if len(self.periods) == 1:
            return

        for use in self.uses:
            fact = use.fact
            if fact.period is None or fact.kind is FactKind.PERIOD:
                continue

            if fact.other is not None:
                if not self._is_compared(use, fact.period, fact.other):
                    self._add(
                        Rule.PERIODS,
                        f"{_quote(use)}: name p{fact.period} before it, and directly"
                        f" after it p{fact.other} as what it is compared with",
                    )
            elif not self._is_last_named(use.start, fact.period):
                self._add(
                    Rule.PERIODS,
                    f"{_quote(use)}: name its period p{fact.period} before it, and no"
                    " other period in between",
                )

    def _is_last_named(self, position: int, number: int) -> bool:
        """Tell whether the last period named before the position is this one."""
        earlier = [mark for mark in self.marks if mark.end <= position]
        return bool(earlier) and earlier[-1].numbers == {number}

    def _is_compared(self, use: _Use, first: int, second: int) -> bool:
        """Tell whether it is said of the first period, compared with the second."""
        start, end = self._sentence_of(use)
        compared = self._find_compared()
        subjects = [
            mark
            for mark in self.marks
            if mark.end <= use.start and mark not in compared
        ]
        if not subjects or subjects[-1].numbers != {first}:
            return False

        # "This" is the value before, so it has to be of the first period.
        values = [
            other
            for other in self.uses
            if subjects[-1].end <= other.start < use.start
            and other.fact.kind in _LABELED
        ]
        if values and values[-1].fact.period != first:
            return False

        after = [mark for mark in self.marks if use.end <= mark.start < end]
        before = [mark for mark in compared if start <= mark.start < use.start]
        others = after[:1] if after and after[0] in compared else before[-1:]
        return bool(others) and others[0].numbers == {second}

    def _find_compared(self) -> list[_Mark]:
        """Find the periods after words such as "than", with their dates."""
        compared: list[_Mark] = []
        previous: _Mark | None = None
        for mark in self.marks:
            follows = (
                previous is not None
                and previous in compared
                and mark.is_reference
                and not self.own_words[previous.end : mark.start].strip(PUNCTUATION)
            )
            # «с ноябрем» has the preposition of «по сравнению с» in it.
            text = self.own_words[: mark.start]
            name = self.own_words[mark.start : mark.end].lower()
            if (
                follows
                or COMPARED_NEXT.search(text)
                or (
                    name.startswith(("с ", "со "))
                    and re.search(r"сравнени\w+\s*$", text, re.IGNORECASE)
                )
            ):
                compared.append(mark)
            previous = mark
        return compared

    # 5. Directions and amounts come from the backend.
    def _check_comparisons(self) -> None:
        text = self._without_labels()
        if DIRECTIONS.search(text) or self._has_side_of_nothing():
            self._add(
                Rule.COMPARISONS,
                "Write no difference, change or direction in your own words: only the"
                " references with than or same in their name state one",
            )
        # "All the time" can also be read as the name of all data.
        if AMOUNTS.search(text) or ALL_THE_TIME.search(self.own_words):
            self._add(Rule.COMPARISONS, "Write no amount such as most, almost or often")
        if any(
            YES_OR_NO.search(self.own_words[start:end]) for start, end in self.sentences
        ):
            self._add(Rule.COMPARISONS, "Do not answer with yes or no")
        for match in THAN.finditer(self.own_words):
            before = [use for use in self.uses if use.end <= match.start()]
            if not before or before[-1].fact.kind is not FactKind.DIFFERENCE:
                self._add(
                    Rule.COMPARISONS,
                    "Write than only after a reference that states a difference",
                )

    def _has_side_of_nothing(self) -> bool:
        """Tell whether "above" alone could be a comparison and not a part of time."""
        for label in self.labels:
            if not BARE_SIDE.fullmatch(label[0]):
                continue

            part = _name_of(label)
            if not any(
                use.fact.measure is part
                and (
                    self._matches(SHORT_VERBS, label.end(), use.start)
                    or self._matches(AFTER_VALUE, use.end, label.start())
                )
                for use in self.uses
            ):
                return True

        return False

    # 6. A percentage of the time that has data is not one of the period.
    def _check_shares(self) -> None:
        shares = [
            use
            for use in self.uses
            if use.fact.unit is RangeUnit.PERCENTAGE
            or (use.fact.kind is FactKind.DIFFERENCE and use.fact.measure in _PARTS)
        ]
        # "Of November" and «ноября», but not "in November" or "yesterday".
        possessive = [
            name
            for name in self.names
            if (text := self.own_words[name.start : name.end].lower()).startswith("of ")
            or (self.russian and not WITH_PREPOSITION.match(text))
            and text not in ("вчера", "сегодня")
        ]
        marked = _blank_spans(self.own_words, possessive, PERIOD_MARK)
        called = any(OF_PERIOD.match(marked, use.end) for use in shares)
        for match in SHARE_OF_PERIOD.finditer(marked):
            following = [
                use
                for use in self.uses
                if use.start >= match.end() and use.fact.kind in _LABELED
            ]
            called |= not following or following[0].fact.kind is not FactKind.COVERAGE
        if called:
            self._add(
                Rule.SHARES,
                "A percentage in, below or above the range is one of the time that has"
                " data. Never call it a percentage of the period or of measurements",
            )

    # 7. The answer describes the facts and nothing else.
    def _check_claims(self) -> None:
        text = self._without_labels()
        if CLAIMS.search(text):
            self._add(
                Rule.CLAIMS,
                "State the facts only: no reason, guess, judgement, diagnosis or"
                " advice",
            )
        for start, end in self.sentences:
            sentence = self.own_words[start:end]
            uses = [use for use in self.uses if start <= use.start < end]
            if not uses and LETTER.search(sentence):
                self._add(
                    Rule.CLAIMS,
                    "Every sentence needs a reference: leave out the others",
                )
            # "There is not enough data" can stand next to a statement of the same.
            may_deny = {use.fact.kind for use in uses} <= {
                FactKind.TOO_FEW,
                FactKind.DATA_RANGE,
                FactKind.PERIOD,
            } and any(
                use.fact.kind is FactKind.TOO_FEW or use.fact.reference == "no_data"
                for use in uses
            )
            if NEGATIONS.search(sentence) and not may_deny:
                self._add(Rule.CLAIMS, "Do not say what is not so")

    # 8. In the language of the question.
    def _check_language(self) -> None:
        own, other = (CYRILLIC, "Russian") if self.russian else (LATIN, "English")
        letters = LETTER.findall(self.own_words)
        if not letters or not all(own.match(letter) for letter in letters):
            self._add(Rule.LANGUAGE, f"Write in {other} only")

    def _add(self, rule: Rule, message: str) -> None:
        self.violations.add(rule, message)

    def _leave_out_periods_of_coverage(self) -> None:
        """Leave out "of this week" after a Coverage, which is that of its period."""
        for use in self.uses:
            if use.fact.kind is not FactKind.COVERAGE:
                continue
            if found := COVERED_PERIOD.match(self.own_words, use.end):
                self.own_words = (
                    self.own_words[: use.end]
                    + _blank(found)
                    + self.own_words[found.end() :]
                )

    def _find_names(self) -> list[_Mark]:
        """Find the periods in words, with the vocabulary that reads questions."""
        names = []
        position = 0
        while position < len(self.own_words):
            if position and self.own_words[position - 1].isalnum():
                position += 1
                continue

            found = _match_name(self.own_words, position)
            if found is None:
                position += 1
                continue

            period, end = found
            numbers = frozenset(
                number
                for number, asked in enumerate(self.periods, start=1)
                if period is not None and _is_same(period, asked)
            )
            names.append(_Mark(position, end, numbers))
            position = end

        return names

    def _find_marks(self) -> list[_Mark]:
        """Return the names and the dates of periods that tell which one is meant."""
        dates = [
            _Mark(use.start, use.end, frozenset({use.fact.period or 0}), True)
            for use in self.uses
            if use.fact.kind is FactKind.PERIOD
        ]
        names = []
        for name in self.names:
            if len(name.numbers) > 1:
                # November of which year? The dates tell it, if they follow.
                own = [
                    mark
                    for mark in dates
                    if mark.start >= name.end
                    and not self.text[name.end : mark.start].strip(PUNCTUATION)
                    and mark.numbers <= name.numbers
                ]
                if not own:
                    continue
                name = replace(name, numbers=own[0].numbers)
            names.append(name)

        return sorted([*names, *dates], key=lambda mark: mark.start)

    def _sentence_of(self, use: _Use) -> tuple[int, int]:
        # A sentence can consist of a reference alone.
        return next(
            (start, end) for start, end in self.sentences if start <= use.start < end
        )

    def _between_uses(self, use: _Use) -> str:
        """Return the words between the reference before and this one."""
        start, _ = self._sentence_of(use)
        earlier = [other.end for other in self.uses if other.end <= use.start]
        return self.own_words[max([start, *earlier]) : use.start]

    def _with_limits_marked(self) -> str:
        limits = [
            _Mark(use.start, use.end, frozenset())
            for use in self.uses
            if use.fact.kind is FactKind.LIMITS
        ]
        return _blank_spans(self.own_words, limits, LIMITS_MARK)

    def _without_labels(self) -> str:
        """Leave out what values are called: "lowest" is no judgement."""
        return _blank_spans(
            self.without_names,
            [_Mark(m.start(), m.end(), frozenset()) for m in self.labels],
        )


_LABELED = (FactKind.VALUE, FactKind.DIFFERENCE, FactKind.COVERAGE)
_PARTS = tuple(RangePart)


def _normalise(text: str) -> str:
    """As in a question. Not the line breaks, which end a sentence."""
    return re.sub(r"[^\S\n]+", " ", _fold(unicodedata.normalize("NFC", text)))


def _fold(text: str) -> str:
    """Leave the length as it is."""
    text = text.replace("ё", "е").replace("Ё", "Е").replace("’", "'")
    return re.sub("[‐‑−]", "-", text)


def _blank(match: re.Match[str]) -> str:
    return " " * len(match[0])


def _blank_spans(text: str, marks: Sequence[_Mark], filler: str = "") -> str:
    for mark in marks:
        length = mark.end - mark.start
        text = text[: mark.start] + filler.ljust(length)[:length] + text[mark.end :]
    return text


def _match_name(text: str, position: int) -> tuple[Period | None, int] | None:
    """Return the period and its end. Without a period it is none that exists."""
    if match := RUSSIAN_CALENDAR.match(text, position):
        which = "this" if match["which"].lower() in ("эт", "текущ") else "previous"
        name = f"{which}_{UNIT_NAMES[match['unit'].lower()]}"
        return _PERIOD_ADAPTER.validate_python({"period": name}), match.end()

    if match := ALL_DATA.match(text, position):
        return AllData(period="all_data"), match.end()

    for pattern, read in PERIODS:
        if match := pattern.match(text, position):
            try:
                return _PERIOD_ADAPTER.validate_python(read(match)), match.end()
            except (PhraseError, ValidationError):
                return None, match.end()

    for month, pattern in enumerate(RUSSIAN_MONTHS, start=1):
        if match := pattern.match(text, position):
            return Month(period="month", month=month), match.end()

    return None


def _is_same(named: Period, asked: Period) -> bool:
    """Tell whether the name fits the period. It can leave out the year."""
    if isinstance(named, Month) and isinstance(asked, Month):
        return named.month == asked.month and named.year in (None, asked.year)
    if (hours := _hours_of(named)) is not None:
        return hours == _hours_of(asked)
    return named == asked


def _hours_of(period: Period) -> int | None:
    """The last week and the last 7 days are the same."""
    match period:
        case LastHours(n=n):
            return n
        case LastDays(n=n):
            return n * 24
        case LastWeeks(n=n):
            return n * 7 * 24
        case _:
            return None


def _what_to_call(fact: Fact) -> object:
    return FactKind.COVERAGE if fact.kind is FactKind.COVERAGE else fact.measure


def _name_of(label: re.Match[str]) -> object:
    return LABEL_NAMES[int((label.lastgroup or "l0")[1:])]


def _describe(fact: Fact) -> str:
    match fact.measure:
        case Statistic.MEAN:
            return "the average"
        case Statistic.MINIMUM:
            return "the minimum"
        case Statistic.MAXIMUM:
            return "the maximum"
        case Statistic.MEASUREMENT_COUNT:
            return "the number of measurements"
        case RangePart.IN_RANGE:
            return "the time in the target range"
        case RangePart.BELOW_RANGE:
            return "the time below the target range"
        case RangePart.ABOVE_RANGE:
            return "the time above the target range"
        case None:
            return "how much of the period the data covers"


def _quote(use: _Use) -> str:
    return f"{{{use.fact.reference}}}"


def _list(references: Sequence[str]) -> str:
    return ", ".join(f"{{{reference}}}" for reference in references)
