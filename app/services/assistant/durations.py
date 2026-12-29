"""Lengths of time: how results give them, and which of them an answer states."""

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from app.services.assistant.text import NUMBER, normalise, to_float

# From long to short.
_UNITS = {
    "week": r"weeks?|недел[а-яё]*|нед",
    "day": r"days?|d|день|дн(?:я|ей|и)?|д|сут(?:ки|ок)",
    # Not "часть".
    "hour": r"hours?|hrs?|h|час(?!т)[а-яё]*|ч",
    "minute": r"min(?:ute)?s?|m|мин(?:ут[а-яё]*)?|м",
    "second": r"sec(?:ond)?s?|s|сек(?:унд[а-яё]*)?",
}
_ORDER = list(_UNITS)
# Whole days and weeks are normally the length of a period.
_CHECKED = {"hour", "minute", "second"}
_PART = re.compile(
    # Not the minutes of 10:30.
    r"(?<!\d)(?<!\d[.,:])"
    # "20–30 min" or "from 20 to 30 min"
    rf"(?:(?P<range_start>{NUMBER})(?:[-–—]| (?:to|до) ))?"
    rf"(?P<number>{NUMBER})\+?[ \-\u2011]?(?:(?:full|whole|полн[а-яё]+|цел[а-яё]+) )?"
    rf"(?:{'|'.join(f'(?P<{unit}>{words})' for unit, words in _UNITS.items())})"
    # The end of the word.
    r"(?![^\W\d_])",
    re.IGNORECASE,
)
_COMMA_OR_AND = r", ?|,? (?:and|и) "

# The numbers of a length with their units, as they are written: 90 min is not the
# same as 1 h 30 min.
Length = tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class _Part:
    """A number with a unit, such as the hours of 51 h 5 min."""

    start: int
    end: int
    unit: str
    number: float
    # The first number of "20–30 min".
    range_start: float | None
    # "4.2 min" is rather the minimum: the backend gives no parts of minutes.
    may_be_minimum: bool

    @property
    def is_checked(self) -> bool:
        return self.unit in _CHECKED


@dataclass(frozen=True)
class _Mention:
    """A length in a text, with the pieces that can also be separate lengths."""

    start: int
    end: int
    pieces: tuple[Length, ...]

    @property
    def is_checked(self) -> bool:
        return any(unit in _CHECKED for piece in self.pieces for unit, _ in piece)


def format_duration(duration: timedelta) -> str:
    """Give whole minutes, half a minute rounded up, in hours and minutes.

    Never in days, so that the model has nothing to convert.
    """
    minutes = (duration + timedelta(seconds=30)) // timedelta(minutes=1)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{hours} h"] if hours else []
    if minutes or not hours:
        parts.append(f"{minutes} min")

    return " ".join(parts)


def lengths_in_text(text: str) -> set[Length]:
    return {_join(mention.pieces) for mention in _find_mentions(normalise(text))}


def lengths_in_result(result: Mapping[str, Any]) -> set[Length]:
    """Return the durations in a result of a tool."""
    return {
        length
        for name, value in result.items()
        if name.endswith("_duration")
        for length in lengths_in_text(value)
    }


def lengths_in_arguments(arguments: Mapping[str, Any]) -> set[Length]:
    """Return the length of a period that is counted back from now."""
    units = {"last_hours": "hour", "last_days": "day", "last_weeks": "week"}
    unit = units.get(arguments.get("period", ""))
    return {((unit, float(arguments["n"])),)} if unit else set()


def find_own_lengths(answer: str, known: Collection[Length]) -> list[str]:
    """Return the lengths in the answer that are not known, each of them once.

    A length has to be known as a whole and in the same units.
    """
    text = normalise(answer)
    own = [
        text[mention.start : mention.end]
        for mention in _find_mentions(text)
        if mention.is_checked and not _is_known(mention.pieces, known)
    ]
    return list(dict.fromkeys(own))


def states_length(answer: str, lengths: Collection[Length]) -> bool:
    """Tell whether the answer has one of these lengths."""
    return any(
        _is_known(mention.pieces, lengths)
        for mention in _find_mentions(normalise(answer))
    )


def leave_out_lengths(text: str) -> str:
    """Leave them out of a normalised text, but not those in whole days only."""
    kept, position = [], 0
    for mention in _find_mentions(text):
        if mention.is_checked and mention.start >= position:
            kept.append(text[position : mention.start])
            position = mention.end
    kept.append(text[position:])

    return " ; ".join(kept)


def _is_known(pieces: tuple[Length, ...], known: Collection[Length]) -> bool:
    """Tell whether the pieces are known lengths, together or one after another."""
    return not pieces or any(
        _join(pieces[:size]) in known and _is_known(pieces[size:], known)
        for size in range(1, len(pieces) + 1)
    )


def _join(pieces: tuple[Length, ...]) -> Length:
    parts = tuple(part for piece in pieces for part in piece)
    # "24 h 0 min" is 24 h. If there is nothing else, 0 keeps its unit.
    return tuple(part for part in parts if part[1]) or parts[-1:]


def _find_mentions(text: str) -> list[_Mention]:
    groups: list[list[_Part]] = []
    for part in _find_parts(text):
        if groups and _continues(groups[-1][-1], part, text):
            groups[-1].append(part)
        elif not part.may_be_minimum:
            groups.append([part])

    # "3 h and 45 min" is one length, but not in "24 h, 3 h and 45 min".
    listed = [
        re.fullmatch(_COMMA_OR_AND, text[group[-1].end : following[0].start])
        is not None
        for group, following in zip(groups, groups[1:], strict=False)
    ]
    mentions = []
    for index, group in enumerate(groups):
        in_list = any(listed[max(index - 1, 0) : index + 1])
        start, end = group[0].start, group[-1].end
        mentions.append(_Mention(start, end, _split(group, text, in_list=in_list)))
        first = group[0]
        if first.range_start is not None:
            length = ((first.unit, first.range_start),)
            mentions.append(_Mention(start, end, (length,)))

    return mentions


def _find_parts(text: str) -> Iterator[_Part]:
    for match in _PART.finditer(text):
        unit = match.lastgroup or ""
        number, range_start = match["number"], match["range_start"]
        yield _Part(
            start=match.start(),
            end=match.end(),
            unit=unit,
            number=to_float(number),
            range_start=to_float(range_start) if range_start else None,
            may_be_minimum=(
                not number.isdecimal() and match[unit].lower() in ("min", "мин")
            ),
        )


def _continues(before: _Part, part: _Part, text: str) -> bool:
    """Tell whether both can belong to one length."""
    if part.range_start is not None or (
        _ORDER.index(part.unit) <= _ORDER.index(before.unit)
    ):
        return False

    gap = text[before.end : part.start]
    if not before.is_checked and gap.startswith(","):
        # "7 days, 51 h" is a period and a duration in it.
        return False

    return (
        re.fullmatch(rf" ?|{_COMMA_OR_AND}", gap) is not None
        # An abbreviation. Another full stop ends the sentence.
        or (gap in (".", ". ") and text[before.end - 1] in "чЧ")
    )


def _split(group: list[_Part], text: str, *, in_list: bool) -> tuple[Length, ...]:
    """Split a length where its parts can be lengths of their own."""
    pieces: list[Length] = [((group[0].unit, group[0].number),)]
    for before, part in zip(group, group[1:], strict=False):
        piece = ((part.unit, part.number),)
        is_joined = text[before.end : part.start] in ("", " ", ".", ". ")
        # "7 days 51 h" can also be a period and a duration in it.
        if not before.is_checked or (in_list and not is_joined):
            pieces.append(piece)
        else:
            pieces[-1] += piece

    return tuple(pieces)
