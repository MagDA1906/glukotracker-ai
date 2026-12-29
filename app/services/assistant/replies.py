"""Answers the backend gives itself when it cannot tell what the question is about."""

from app.services.assistant.periods import PeriodError
from app.services.assistant.questions import (
    MAX_PERIODS,
    LimitsError,
    NotUnderstoodError,
    QuestionError,
)
from app.services.assistant.text import is_russian

# More would only repeat the question.
_MAX_PARTS = 3
_MAX_LENGTH = 40

_RUSSIAN_HINT = (
    " Можно спросить о среднем, минимуме, максимуме, времени в целевом диапазоне и о"
    " том, за какой период есть данные. Период можно назвать, например, так: «вчера»,"
    " «за последние 7 дней», «на прошлой неделе», «с начала месяца», «в ноябре»,"
    " «с 5 по 12 ноября»."
    " По вопросам лечения обратитесь к врачу."
)
_ENGLISH_HINT = (
    " You can ask about the average, minimum, maximum, time in range and the period"
    " your data covers. Name a period, for example, like this: yesterday, in the last"
    " 7 days, last week, since the start of the month, in November, from 5 to 12"
    " November."
    " For advice on treatment, ask your doctor."
)


def word_question_error(error: QuestionError | PeriodError, question: str) -> str:
    """Say why there are no values, in Russian or else in English."""
    russian = is_russian(question)
    reason = _word_reason(error, russian=russian)
    return reason + (_RUSSIAN_HINT if russian else _ENGLISH_HINT)


def _word_reason(error: QuestionError | PeriodError, *, russian: bool) -> str:
    match error:
        case NotUnderstoodError(parts=parts) if parts:
            quoted = ", ".join(
                f"«{part}»" if russian else f'"{part}"'
                for part in map(_shorten, parts[:_MAX_PARTS])
            )
            return (
                f"Не удалось понять в вопросе: {quoted}. Чтобы не дать значения за"
                " другой период, я их не привожу. Переформулируйте, пожалуйста."
                if russian
                else f"I could not understand this in the question: {quoted}. I give"
                " no values, because they could be for another period. Please put it"
                " differently."
            )
        case NotUnderstoodError():
            return (
                "Не удалось однозначно понять, о каком периоде или о каких пределах"
                " вопрос, поэтому значений нет. Назовите каждый отдельно, у каждого"
                " месяца или даты свой год, а для сравнения оба периода. Всего можно"
                f" назвать не больше {MAX_PERIODS} периодов."
                if russian
                else "It is not clear which period or limits the question is about, so"
                " I give no values. Please name each one separately, each month or"
                " date with its own year, and both periods of a comparison. There can"
                f" be at most {MAX_PERIODS} periods."
            )
        case LimitsError():
            return (
                "Такие пределы не подходят: нижний должен быть больше нуля и меньше"
                " верхнего. Если назван только один, для другого берётся 3,9 или"
                " 10,0 ммоль/л."
                if russian
                else "These limits do not fit: the lower one must be above zero and"
                " below the upper one. If only one is named, 3.9 or 10.0 mmol/L is"
                " used for the other."
            )
        case _:
            return (
                "Такого периода нет: даты не существует, он ещё не начался или начался"
                " слишком давно. Другой период вместо него я не беру."
                if russian
                else "There is no such period: the date does not exist, or the period"
                " has not begun yet or begins too long ago. I do not use another one"
                " instead."
            )


def _shorten(part: str) -> str:
    return part if len(part) <= _MAX_LENGTH else f"{part[:_MAX_LENGTH]}…"
