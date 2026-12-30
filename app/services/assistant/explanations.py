"""Checks what the model wrote about the facts, and puts their values into it.

Eight rules, the same as in docs/adr/0005. References, digits and the inserted values
are exact. Everything else looks for known words: an unusual wording can still pass, so
every one that is found belongs in the tests.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum

from app.services.assistant.facts import (
    MEANINGS,
    Fact,
    FactKind,
    Facts,
    is_named_by_reference,
    name_by_reference,
)
from app.services.assistant.period_names import is_same, match_named_period
from app.services.assistant.periods import Period
from app.services.assistant.text import CYRILLIC, fold
from app.services.assistant.values import RangePart, RangeUnit, Statistic
from app.services.assistant.wordings import (
    ADDS_NOTHING,
    AFTER_VALUE,
    ALL_THE_TIME,
    AMOUNTS,
    BARE_SIDE,
    BEFORE_DATES,
    BEFORE_PERIOD,
    CALLED_LIMITS,
    CLAIMS,
    CLAUSE,
    COMPARED_NEXT,
    CONTINUES,
    COVERED_PERIOD,
    DIRECTIONS,
    FOREIGN,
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
    OUTSIDE,
    PERIOD_MARK,
    PUNCTUATION,
    REFERENCE,
    REPEATED_LIMIT,
    SAYS_DATA,
    SENTENCE,
    SHARE_OF_PERIOD,
    SHORT_VERBS,
    THAN,
    TOO_FEW_REASON,
    TURNS_TO,
    UNIT_AFTER_VALUE,
    UNIT_SIGNS,
    VERB_NEXT,
    WITH_PREPOSITION,
    YES_OR_NO,
    ValueName,
)

# The facts that have to be called what they are.
_VALUES = (FactKind.VALUE, FactKind.DIFFERENCE, FactKind.COVERAGE)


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
        self.compared = self._find_compared()
        self.sentences = [
            (match.start(), match.end()) for match in SENTENCE.finditer(self.own_words)
        ]
        self.labels = list(LABEL.finditer(self._with_limits_marked()))
        self.without_names = _blank_spans(
            self.own_words, [name.span for name in self.names]
        )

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
        if OUTSIDE.search(self.own_words) and not {
            RangePart.BELOW_RANGE,
            RangePart.ABOVE_RANGE,
        } <= {fact.measure for fact in self.facts.values()}:
            self._add(
                Rule.NAMES,
                "The time outside the target range is not asked for: do not name it",
            )
        for use in self.uses:
            if use.fact.kind in _VALUES and self._stands_for_a_period(use):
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

    def _match_labels(self) -> tuple[list[_Use], list[re.Match[str]]]:
        """Find the values without their name, and the names without their value."""
        others = []
        # Each word names one value only.
        used: set[int] = set()
        # What the value before was called. "This" and "that" refer to it.
        earlier: ValueName | None = None
        values = [use for use in self.uses if use.fact.kind in _VALUES]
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
            earlier = _what_to_call(use.fact)

        unused = [
            label
            for index, label in enumerate(self.labels)
            if label.start() not in used
            # The words for measurements and data have other uses.
            and _name_of(label) not in (Statistic.MEASUREMENT_COUNT, FactKind.COVERAGE)
            # What cannot be calculated can be named.
            and not self._only_denies(self._sentence_at(label.start()))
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
                if _name_of(label) == _what_to_call(use.fact)
                and label.start() not in used
            ),
            None,
        )

    def _needs_no_name(self, use: _Use, start: int, earlier: ValueName | None) -> bool:
        """Tell whether it is clear what the value is, and nothing else is said."""
        own = _what_to_call(use.fact)
        return (
            own in (earlier, Statistic.MEASUREMENT_COUNT)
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
                if use.fact.kind in _VALUES
            )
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
        """Tell whether what stands there is said of this period, the last one named."""
        earlier = [mark for mark in self.marks if mark.end <= position]
        if not earlier or earlier[-1].numbers != {number}:
            return False

        last = earlier[-1]
        if last in self.compared and not TURNS_TO.search(
            self.own_words, last.end, position
        ):
            # "Compared with last week, the average was": it is that of the other.
            return False

        # "In October, as in November, the average was": of which one?
        begin, _ = self._sentence_at(last.start)
        others = [
            mark
            for mark in earlier
            if mark.numbers != last.numbers and mark.start >= begin
        ]
        return (
            not others
            or (others[-1] in self.compared and last not in self.compared)
            # With a value of its own, the other one is finished.
            or any(
                begin <= use.start < last.start
                for use in self.uses
                if use.fact.kind in (*_VALUES, FactKind.TOO_FEW)
            )
        )

    def _is_compared(self, use: _Use, first: int, second: int) -> bool:
        """Tell whether it is said of the first period, compared with the second."""
        start, end = self._sentence_of(use)
        subjects = [
            mark
            for mark in self.marks
            if mark.end <= use.start and mark not in self.compared
        ]
        if not subjects or subjects[-1].numbers != {first}:
            return False

        # "This" is the value before, so it has to be of the first period.
        values = [
            other
            for other in self.uses
            if subjects[-1].end <= other.start < use.start
            and other.fact.kind in _VALUES
        ]
        if values and values[-1].fact.period != first:
            return False

        after = [mark for mark in self.marks if use.end <= mark.start < end]
        before = [mark for mark in self.compared if start <= mark.start < use.start]
        if after and after[0] in self.compared:
            return after[0].numbers == {second}
        # "Compared with last week, when it was" is said of last week.
        return (
            bool(before)
            and before[-1].numbers == {second}
            and not TURNS_TO.search(self.own_words, before[-1].end, use.start)
        )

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
            text = self.own_words[max(0, mark.start - 100) : mark.start]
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
        if DIRECTIONS.search(text) or self._has_unexplained_side():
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

    def _has_unexplained_side(self) -> bool:
        """Tell whether "above" alone could be a comparison and not a part of time."""
        for label in self.labels:
            if not BARE_SIDE.fullmatch(label[0]):
                continue

            part = _name_of(label)
            if not any(
                use.fact.measure is part
                and (
                    SHORT_VERBS.fullmatch(self.text, label.end(), use.start)
                    or AFTER_VALUE.fullmatch(self.text, use.end, label.start())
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
        # "Of {p1}" is no name, but it means the same.
        marked = _blank_spans(
            self.own_words,
            [
                *(name.span for name in possessive),
                *(
                    use.span
                    for use in self.uses
                    if use.fact.kind is FactKind.PERIOD
                    and re.search(r"\bof $", self.own_words[: use.start])
                ),
            ],
            PERIOD_MARK,
        )
        called = any(OF_PERIOD.match(marked, use.end) for use in shares)
        for match in SHARE_OF_PERIOD.finditer(marked):
            following = [
                use
                for use in self.uses
                if use.start >= match.end() and use.fact.kind in _VALUES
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
        text = without_labels = self._without_labels()
        for start, end in self.sentences:
            if self._only_denies((start, end)):
                # "Because there are too few measurements" is the fact itself.
                sentence = TOO_FEW_REASON.sub(_blank, text[start:end])
                text = text[:start] + sentence + text[end:]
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
            for added in self._find_additions(without_labels, start, end):
                self._add(Rule.CLAIMS, f'Leave out "{added}": it states no fact')
            if NEGATIONS.search(sentence) and not self._only_denies((start, end)):
                self._add(Rule.CLAIMS, "Do not say what is not so")

    def _find_additions(self, words: str, start: int, end: int) -> Iterator[str]:
        """Find the parts of a sentence that have words of their own but no value."""
        # What cannot be calculated from too few measurements can be named.
        if self._only_denies((start, end)):
            return
        for part in CLAUSE.finditer(self.text, start, end):
            references = [use.end for use in self.uses if part.start() <= use.start]
            after = max((e for e in references if e <= part.end()), default=None)
            position = part.start() if after is None else after
            if not ADDS_NOTHING.fullmatch(words, position, part.end()):
                yield self.own_words[position : part.end()].strip(PUNCTUATION)

    def _only_denies(self, sentence: tuple[int, int]) -> bool:
        """Tell whether it only says that there are too few measurements or none."""
        start, end = sentence
        facts = [use.fact for use in self.uses if start <= use.start < end]
        return any(
            fact.kind is FactKind.TOO_FEW or fact.reference == "no_data"
            for fact in facts
        ) and not any(fact.kind in _VALUES for fact in facts)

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

            found = match_named_period(self.own_words, position)
            if found is None:
                position += 1
                continue

            period, end = found
            numbers = frozenset(
                number
                for number, asked in enumerate(self.periods, start=1)
                if period is not None and is_same(period, asked)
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

    def _with_limits_marked(self) -> str:
        limits = [use.span for use in self.uses if use.fact.kind is FactKind.LIMITS]
        return _blank_spans(self.own_words, limits, LIMITS_MARK)

    def _without_labels(self) -> str:
        """Leave out what values are called: "lowest" is no judgement."""
        return _blank_spans(self.without_names, [m.span() for m in self.labels])


_PARTS = tuple(RangePart)


def _normalise(text: str) -> str:
    """As in a question. Not the line breaks, which end a sentence."""
    return re.sub(r"[^\S\n]+", " ", fold(unicodedata.normalize("NFC", text)))


def _blank(match: re.Match[str]) -> str:
    return " " * len(match[0])


def _blank_spans(text: str, spans: Iterable[tuple[int, int]], filler: str = "") -> str:
    for start, end in spans:
        length = end - start
        text = text[:start] + filler.ljust(length)[:length] + text[end:]
    return text


def _what_to_call(fact: Fact) -> ValueName | None:
    return FactKind.COVERAGE if fact.kind is FactKind.COVERAGE else fact.measure


def _name_of(label: re.Match[str]) -> ValueName:
    return LABEL_NAMES[int((label.lastgroup or "l0")[1:])]


def _describe(fact: Fact) -> str:
    if fact.measure is None:
        return "how much of the period the data covers"
    return MEANINGS[fact.measure]


def _quote(use: _Use) -> str:
    return f"{{{use.fact.reference}}}"


def _list(references: Sequence[str]) -> str:
    return ", ".join(f"{{{reference}}}" for reference in references)
