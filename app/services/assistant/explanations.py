"""Checks what the model wrote about the facts, and puts their values into it.

The rules of docs/adr/0005, without those for percentages of the time and for several
periods, which no answer has yet. References, digits and the inserted values are exact.
Everything else looks for known words: an unusual wording can still pass, so every one
that is found belongs in the tests.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum

from app.services.assistant.facts import (
    Fact,
    FactKind,
    Facts,
    is_named_by_reference,
    name_by_reference,
)
from app.services.assistant.period_names import is_same, match_named_period
from app.services.assistant.periods import (
    CurrentOrPrevious,
    Dates,
    PastDays,
    PastHours,
    PastMonths,
    PastWeeks,
    Period,
)
from app.services.assistant.text import CYRILLIC, blank, fold
from app.services.assistant.vocabulary import TIME_WORDS
from app.services.assistant.wordings import (
    ADDS_NOTHING,
    AFTER_VALUE,
    ALL_THE_TIME,
    AMOUNTS,
    BEFORE_COUNT,
    BEFORE_DATES,
    BEFORE_PERIOD,
    CLAIMS,
    CLAUSE,
    CONTINUES,
    COVERED_PERIOD,
    DIRECTIONS,
    FOREIGN,
    IS_BEFORE,
    LABEL,
    LABEL_NAMES,
    LATIN,
    LETTER,
    NEGATIONS,
    NOT_COUNTED,
    NUMBER_OF,
    NUMBER_WORDS,
    OF_THE_TIME,
    ONLY,
    OUTSIDE,
    PLAIN_WORD,
    PUNCTUATION,
    REFERENCE,
    RUSSIAN_UNITS,
    SENTENCE,
    TOO_FEW,
    TOO_FEW_REASON,
    TOO_FEW_WORD,
    UNIT_AFTER_VALUE,
    UNIT_SIGNS,
    VERB_NEXT,
    WHICH,
    WORD,
    YES_OR_NO,
    ValueName,
)

# The facts that have to be called what they are.
_CALLED = {
    FactKind.AVERAGE: ValueName.AVERAGE,
    FactKind.COVERAGE: ValueName.COVERAGE,
}
# Everything but the period. The number of measurements has its noun already, so it does
# not have to be called anything.
_VALUES = {*_CALLED, FactKind.MEASUREMENT_COUNT}


class Rule(Enum):
    """What an answer can break. The names are logged."""

    REFERENCES = "references"
    NUMBERS = "numbers"
    NAMES = "names"
    PERIODS = "periods"
    COMPARISONS = "comparisons"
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
class _Name:
    """The name of a period in the text."""

    start: int
    end: int
    # Whether it is the one of the question.
    is_own: bool

    @property
    def span(self) -> tuple[int, int]:
        return self.start, self.end


@dataclass(frozen=True)
class _Use:
    """A reference in the text."""

    start: int
    end: int
    fact: Fact

    @property
    def span(self) -> tuple[int, int]:
        return self.start, self.end


def insert_values(text: str, facts: Facts) -> str:
    """Put the values in place of their references. The text has to be checked."""
    return REFERENCE.sub(lambda match: facts[match[1]].text, text)


def find_violations(
    text: str, facts: Facts, *, period: Period, russian: bool
) -> Violations:
    """Return what is wrong with a text that is clean."""
    return _Check(text, facts, period, russian).run()


class _Check:
    def __init__(self, text: str, facts: Facts, period: Period, russian: bool) -> None:
        self.text = _normalise(text)
        self.facts = facts
        self.period = period
        self.russian = russian
        self.violations = Violations()
        self.uses = [
            _Use(match.start(), match.end(), facts[match[1]])
            for match in REFERENCE.finditer(self.text)
            if match[1] in facts
        ]
        # Everything below has the same length, so that positions stay the same.
        self.own_words = REFERENCE.sub(blank, self.text)
        self._leave_out_periods_of_coverage()
        self.names = self._find_names()
        self.sentences = [
            (match.start(), match.end()) for match in SENTENCE.finditer(self.own_words)
        ]
        self.labels = list(LABEL.finditer(self.own_words))
        self.without_names = _blank_spans(
            self.own_words, [name.span for name in self.names]
        )

    def run(self) -> Violations:
        self._check_references()
        self._check_numbers()
        self._check_names_of_values()
        self._check_periods()
        self._check_comparisons()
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
            self._add_name_of_period(Rule.NUMBERS)
        if UNIT_SIGNS.search(self.own_words) or any(
            UNIT_AFTER_VALUE.match(self.own_words, use.end)
            for use in self.uses
            if use.fact.kind in _VALUES
        ):
            self._add(
                Rule.NUMBERS,
                "Write no unit and no percent sign: the references have them already",
            )

    # 3. Each value is called what it is, and the dates have their place.
    def _check_names_of_values(self) -> None:
        was = "было" if self.russian else "was"
        others, unused = self._match_labels()
        for use in others:
            self._add(
                Rule.NAMES,
                f"{_quote(use)}: say directly before it that it is"
                f" {_describe(use.fact)}, and call it nothing else",
            )
        for label in unused:
            self._add(
                Rule.NAMES,
                f'"{label[0]}" is said of no value: leave it out, and never say'
                " yourself whether a value is in, above or below the range",
            )
        if OUTSIDE.search(self.own_words):
            self._add(
                Rule.NAMES,
                "The time outside the target range is not asked for: do not name it",
            )
        for use in self.uses:
            if use.fact.kind is FactKind.TOO_FEW and self._stands_for_the_average(use):
                there_are = "есть только" if self.russian else "there are only"
                self._add(
                    Rule.NAMES,
                    f"{_quote(use)}: it is not the average. Write it such as"
                    f' "{there_are} {_quote(use)}"',
                )
            if use.fact.kind in _VALUES and self._stands_for_a_period(use):
                self._add(
                    Rule.NAMES,
                    f"{_quote(use)}: it is no date. Never write it in brackets or"
                    f' directly after the name of a period, but such as "{was}'
                    f' {_quote(use)}"',
                )
            if use.fact.kind is FactKind.MEASUREMENT_COUNT and self._is_said_of_glucose(
                use
            ):
                you_have = "у вас" if self.russian else "you have"
                self._add(
                    Rule.NAMES,
                    f"{_quote(use)}: it is no value of glucose. Write it such as"
                    f' "{you_have} {_quote(use)}"',
                )
            if use.fact.kind is FactKind.PERIOD and not self._has_its_place(use):
                self._add(
                    Rule.NAMES,
                    f"{_quote(use)}: write it only directly after the name of the"
                    " period",
                )

        if FactKind.AVERAGE in self.facts and NUMBER_OF.search(self.own_words):
            self._add(Rule.NAMES, "The number of measurements is not asked for")

    def _match_labels(self) -> tuple[list[_Use], list[re.Match[str]]]:
        """Find the values without their name, and the names without their value."""
        others = []
        # Each word names one value only.
        used: set[int] = set()
        # What the value before was called. "This" and "that" refer to it.
        earlier: ValueName | None = None
        values = [use for use in self.uses if use.fact.kind in _CALLED]
        for index, use in enumerate(values):
            start, end = self._sentence_of(use)
            if index:
                start = max(start, values[index - 1].end)
            if index + 1 < len(values):
                end = min(end, values[index + 1].start)
            label = self._find_label(use, start, end, used)
            if label is not None:
                used.add(label)
            elif not self._needs_no_name(use, start, earlier):
                others.append(use)
            earlier = _CALLED[use.fact.kind]

        # The word for measurements has other uses. "The data covers all of it" is a
        # claim, unless the Coverage is given.
        repeatable = {ValueName.MEASUREMENT_COUNT}
        if FactKind.COVERAGE in self.facts:
            repeatable.add(ValueName.COVERAGE)
        unused = [
            label
            for index, label in enumerate(self.labels)
            if label.start() not in used
            and _name_of(label) not in repeatable
            # What cannot be calculated can be named.
            and not (
                _name_of(label) in (ValueName.AVERAGE, ValueName.COVERAGE)
                and self._says_too_few(self._sentence_at(label.start()))
            )
            and not self._is_repeated(index, used)
        ]
        return others, unused

    def _find_label(
        self, use: _Use, start: int, end: int, used: set[int]
    ) -> int | None:
        """Return where it is called what it is."""
        before = [m for m in self.labels if start <= m.start() and m.end() <= use.start]
        after = [m for m in self.labels if use.end <= m.start() and m.end() <= end]
        candidates = before[-1:]
        if after and AFTER_VALUE.fullmatch(self.text, use.end, after[0].start()):
            candidates.append(after[0])
        return next(
            (
                label.start()
                for label in candidates
                if _name_of(label) is _CALLED[use.fact.kind]
                and label.start() not in used
            ),
            None,
        )

    def _needs_no_name(self, use: _Use, start: int, earlier: ValueName | None) -> bool:
        """Tell whether it is clear what the value is, and nothing else is said."""
        return (
            _CALLED[use.fact.kind] is earlier
            and CONTINUES.fullmatch(self.without_names, start, use.start) is not None
        )

    def _is_repeated(self, index: int, used: set[int]) -> bool:
        """Tell whether the next name is the same, and it is that of a value.

        "In the target range you spent more time" would have none.
        """
        if index + 1 == len(self.labels):
            return False
        label, following = self.labels[index : index + 2]
        return (
            _name_of(label) == _name_of(following)
            and following.start() in used
            and self._sentence_at(label.start()) == self._sentence_at(following.start())
            and not any(
                label.end() <= use.start < following.start()
                for use in self.uses
                if use.fact.kind in _CALLED
            )
        )

    def _stands_for_a_period(self, use: _Use) -> bool:
        """Tell whether the value stands where a period or its dates belong."""
        return (
            use.fact.kind is FactKind.AVERAGE
            and BEFORE_PERIOD.search(self._between_uses(use)) is not None
        ) or any(
            name.end <= use.start and self.text[name.end : use.start].strip() == "("
            for name in self.names
        )

    def _stands_for_the_average(self, use: _Use) -> bool:
        """Tell whether it says that the average was a number of measurements."""
        start, _ = self._sentence_of(use)
        verb = IS_BEFORE.search(self.own_words, start, use.start)
        return verb is not None and any(
            _name_of(label) is ValueName.AVERAGE
            for label in self.labels
            if start <= label.start() < verb.start()
        )

    def _is_said_of_glucose(self, use: _Use) -> bool:
        """Tell whether the number of measurements is said to be something else."""
        start, _ = self._sentence_of(use)
        is_counted = any(
            _name_of(label) is ValueName.MEASUREMENT_COUNT
            for label in self.labels
            if start <= label.start() < use.start
        )
        return not is_counted and (
            NOT_COUNTED.search(self.own_words, start, use.start) is not None
        )

    def _has_its_place(self, use: _Use) -> bool:
        """Tell whether the dates stand where the name of their period belongs."""
        if OF_THE_TIME.match(self.own_words, use.end):
            return False

        for name in self.names:
            if name.end <= use.start and not self.text[name.end : use.start].strip(
                PUNCTUATION
            ):
                return name.is_own

        gap = self._between_uses(use).strip(PUNCTUATION)
        if gap:
            return any(m.end() == len(gap) for m in BEFORE_DATES.finditer(gap))
        start, _ = self._sentence_of(use)
        begins = not self.text[start : use.start].strip(PUNCTUATION)
        return begins and not VERB_NEXT.match(self.own_words, use.end)

    # 4. Every period is the one of the question.
    def _check_periods(self) -> None:
        if any(
            not name.is_own or WHICH.search(self.own_words, 0, name.start)
            for name in self.names
        ) or TIME_WORDS.search(self.without_names):
            self._add(
                Rule.PERIODS,
                "Name no time and no period that the question does not have, and call"
                " the period as you were told",
            )
            self._add_name_of_period(Rule.PERIODS)

    def _add_name_of_period(self, rule: Rule) -> None:
        if is_named_by_reference(self.period):
            name = name_by_reference(russian=self.russian)
            self._add(rule, f'Call the period only "{name}"')

    # 5. The model compares nothing.
    def _check_comparisons(self) -> None:
        text = self._without_labels()
        if DIRECTIONS.search(text):
            self._add(
                Rule.COMPARISONS, "Write no difference, change, comparison or direction"
            )
        # "All the time" can also be read as the name of all data.
        if AMOUNTS.search(text) or ALL_THE_TIME.search(self.own_words):
            self._add(Rule.COMPARISONS, "Write no amount such as most, almost or often")
        if any(
            YES_OR_NO.search(self.own_words[start:end]) for start, end in self.sentences
        ):
            self._add(Rule.COMPARISONS, "Do not answer with yes or no")

    # 7. The answer describes the facts and nothing else.
    def _check_claims(self) -> None:
        text = without_labels = self._without_labels()
        for start, end in self.sentences:
            if self._says_too_few((start, end)):
                # "Because there are too few measurements" is the fact itself.
                sentence = TOO_FEW_REASON.sub(blank, text[start:end])
                text = text[:start] + sentence + text[end:]
        if CLAIMS.search(text):
            self._add(
                Rule.CLAIMS,
                "State the facts only: no reason, guess, judgement, diagnosis or"
                " advice",
            )
        if FactKind.TOO_FEW in self.facts and not TOO_FEW.search(self.own_words):
            self._add(Rule.CLAIMS, "Say that this is not enough to calculate it")
        if FactKind.MEASUREMENT_COUNT in self.facts and (
            ONLY.search(self.own_words)
            or any(
                BEFORE_COUNT.search(self.own_words, 0, use.start)
                for use in self.uses
                if use.fact.kind is FactKind.MEASUREMENT_COUNT
            )
        ):
            self._add(Rule.CLAIMS, "Do not say whether it is many or few, such as only")
        for start, end in self.sentences:
            sentence = self.own_words[start:end]
            uses = [use for use in self.uses if start <= use.start < end]
            if not uses and LETTER.search(sentence):
                self._add(
                    Rule.CLAIMS,
                    "Every sentence needs a reference: leave out the others",
                )
            for added in self._find_additions(without_labels, start, end):
                self._add(Rule.CLAIMS, f'Leave out "{added}": it states no fact')
            if NEGATIONS.search(sentence) and not self._says_too_few((start, end)):
                self._add(Rule.CLAIMS, "Do not say what is not so")
            if others := self._find_other_words(without_labels, start, end):
                self._add(
                    Rule.CLAIMS,
                    f"Leave out these words, or write it more simply: {others}",
                )

    def _find_other_words(self, words: str, start: int, end: int) -> str:
        """Find the words that no answer needs, whatever they say."""
        says_too_few = self._says_too_few((start, end))
        found = [
            word[0]
            for word in WORD.finditer(words, start, end)
            if not PLAIN_WORD.fullmatch(word[0])
            and not (says_too_few and TOO_FEW_WORD.fullmatch(word[0]))
        ]
        return ", ".join(f'"{word}"' for word in dict.fromkeys(found))

    def _find_additions(self, words: str, start: int, end: int) -> Iterator[str]:
        """Find the parts of a sentence that have words of their own but no value."""
        # What cannot be calculated from too few measurements can be named.
        if self._says_too_few((start, end)):
            return
        for part in CLAUSE.finditer(self.text, start, end):
            references = [use.end for use in self.uses if part.start() <= use.start]
            after = max((e for e in references if e <= part.end()), default=None)
            position = part.start() if after is None else after
            if not ADDS_NOTHING.fullmatch(words, position, part.end()):
                yield self.own_words[position : part.end()].strip(PUNCTUATION)

    def _says_too_few(self, sentence: tuple[int, int]) -> bool:
        """Tell whether it says that there are too few measurements."""
        start, end = sentence
        facts = [use.fact for use in self.uses if start <= use.start < end]
        return any(fact.kind is FactKind.TOO_FEW for fact in facts)

    # 8. In the language of the question.
    def _check_language(self) -> None:
        own, other = (CYRILLIC, "Russian") if self.russian else (LATIN, "English")
        letters = LETTER.findall(self.own_words)
        if (
            not letters
            or not all(own.match(letter) for letter in letters)
            or FOREIGN.search(self.own_words)
        ):
            self._add(Rule.LANGUAGE, f"Write in {other} only")

    def _add(self, rule: Rule, message: str) -> None:
        self.violations.add(rule, message)

    def _leave_out_periods_of_coverage(self) -> None:
        """Leave out "of this week" after a Coverage, which is that of its period."""
        for use in self.uses:
            if use.fact.kind is not FactKind.COVERAGE:
                continue
            found = COVERED_PERIOD.match(self.own_words, use.end)
            # Another unit stays, and is then a period that the question does not have.
            if found and _unit_of(found) in ("period", _unit_of_period(self.period)):
                self.own_words = (
                    self.own_words[: use.end]
                    + blank(found)
                    + self.own_words[found.end() :]
                )

    def _find_names(self) -> list[_Name]:
        """Find the periods in words, with the vocabulary that reads questions."""
        names = []
        position = 0
        while position < len(self.own_words):
            if position and self.own_words[position - 1].isalnum():
                position += 1
                continue

            found = match_named_period(self.own_words, position)
            if found is None:
                position += 1
                continue

            period, end = found
            is_own = period is not None and is_same(period, self.period)
            names.append(_Name(position, end, is_own))
            position = end

        return names

    def _sentence_of(self, use: _Use) -> tuple[int, int]:
        return self._sentence_at(use.start)

    def _sentence_at(self, position: int) -> tuple[int, int]:
        # A sentence can consist of a reference alone.
        return next(
            (start, end) for start, end in self.sentences if start <= position < end
        )

    def _between_uses(self, use: _Use) -> str:
        """Return the words between the reference before and this one."""
        start, _ = self._sentence_of(use)
        earlier = [other.end for other in self.uses if other.end <= use.start]
        return self.own_words[max([start, *earlier]) : use.start]

    def _without_labels(self) -> str:
        """Leave out what values are called: "lowest" is no judgement."""
        return _blank_spans(self.without_names, [m.span() for m in self.labels])


def _normalise(text: str) -> str:
    """As in a question. Not the line breaks, which end a sentence."""
    return re.sub(r"[^\S\n]+", " ", fold(unicodedata.normalize("NFC", text)))


def _blank_spans(text: str, spans: Iterable[tuple[int, int]]) -> str:
    for start, end in spans:
        text = text[:start] + " " * (end - start) + text[end:]
    return text


def _name_of(label: re.Match[str]) -> ValueName:
    return LABEL_NAMES[int((label.lastgroup or "l0")[1:])]


def _unit_of(covered: re.Match[str]) -> str:
    if covered["russian"]:
        return RUSSIAN_UNITS[covered["russian"].lower()]
    return covered["english"].lower()


def _unit_of_period(period: Period) -> str:
    """Return what one of it is called, or "period" if it has no such name."""
    match period:
        case Dates(start=start, end=end) if start == end:
            return "day"
        case PastDays(n=7):
            return "week"
        case PastDays(n=1) | PastHours(n=24):
            return "day"
        case PastMonths(n=12):
            return "year"
        case PastWeeks(n=1) | PastMonths(n=1):
            return period.kind.removeprefix("past_").removesuffix("s")
        case PastHours() | PastDays() | PastWeeks() | PastMonths():
            return "period"
        case CurrentOrPrevious(kind="today" | "yesterday"):
            return "day"
        case _:
            return period.kind.split("_")[-1]


def _describe(fact: Fact) -> str:
    if fact.kind is FactKind.COVERAGE:
        return "how much of the period the data covers"
    return "the average glucose"


def _quote(use: _Use) -> str:
    return f"{{{use.fact.kind.value}}}"


def _list(references: Sequence[str]) -> str:
    return ", ".join(f"{{{reference}}}" for reference in references)
