"""Refusals and clarifications. The backend words them itself, without values."""

from app.services.assistant.periods import PeriodError
from app.services.assistant.questions import (
    NotUnderstoodError,
    OwnLimitsError,
    PartOfTimeError,
    QuestionError,
    SeveralPeriodsError,
)
from app.services.assistant.tools import DeclineReason

# More would only repeat the question.
_MAX_PARTS = 3
_MAX_LENGTH = 40

type _Text = tuple[str, str]

# Everything is in Russian and in English.
_ONLY_AVERAGE: _Text = (
    " Пока я умею считать только среднее за один период. Спросите, например: «какой был"
    " средний сахар на прошлой неделе?»",
    " For now I can only calculate the average of one period. Ask, for example: what"
    " was my average glucose last week?",
)
_PERIODS: _Text = (
    " Назовите один точный период, например: «вчера», «за 10 дней», «на прошлой"
    " неделе», «с начала месяца», «в ноябре», «с 5 по 12 ноября», «прошлой ночью».",
    " Name one exact period, for example: yesterday, in the last 10 days, last week,"
    " since the start of the month, in November, from 5 to 12 November, last night.",
)
_DOCTOR: _Text = (
    " По вопросам лечения обратитесь к врачу.",
    " For advice on treatment, ask your doctor.",
)

_DECLINED: dict[DeclineReason, tuple[_Text, ...]] = {
    DeclineReason.OTHER_CALCULATION: (
        ("Такой расчёт пока недоступен.", "This calculation is not available yet."),
        _ONLY_AVERAGE,
    ),
    DeclineReason.SEVERAL_QUESTIONS: (
        (
            "Здесь несколько вопросов сразу, а ответить я могу только на один.",
            "These are several questions at once, and I can only answer one.",
        ),
        _ONLY_AVERAGE,
    ),
    DeclineReason.PART_OF_THE_TIME: (
        (
            "Отобрать данные по времени суток, дням недели, еде или занятиям нельзя, а"
            " значение за весь период было бы ответом на другой вопрос.",
            "Data cannot be selected by time of day, day of the week, meals or"
            " activities, and a value for the whole period would answer another"
            " question.",
        ),
        _ONLY_AVERAGE,
        # The question can also be about a dose before dinner.
        _DOCTOR,
    ),
    DeclineReason.UNCLEAR_PERIOD: (
        (
            "Не удалось однозначно понять, о каком периоде вопрос, поэтому значений"
            " нет.",
            "It is not clear which period the question is about, so I give no values.",
        ),
        _PERIODS,
    ),
    DeclineReason.MEDICAL: (
        (
            "Я не оцениваю показатели, не называю причин и не даю советов по лечению:"
            " с этим вопросом обратитесь к врачу.",
            "I do not judge values, name causes or give advice on treatment: please ask"
            " your doctor.",
        ),
        _ONLY_AVERAGE,
    ),
    DeclineReason.OFF_TOPIC: (
        (
            "Этот вопрос не о ваших измерениях глюкозы.",
            "This question is not about your glucose measurements.",
        ),
        _ONLY_AVERAGE,
    ),
}
_SEVERAL_PERIODS: _Text = (
    "Ответить можно только про один период, и сравнить с другим пока нельзя.",
    "I can only answer about one period, and cannot compare it with another one yet.",
)
_OWN_LIMITS: _Text = (
    "Сравнить среднее с пределом пока нельзя. Спросите само среднее, без предела.",
    "An average cannot be compared with a limit yet. Ask for the average itself,"
    " without a limit.",
)
_NO_SUCH_PERIOD: _Text = (
    "Такого периода нет: даты не существует, он ещё не начался или начался слишком"
    " давно. Другой период вместо него я не беру.",
    "There is no such period: the date does not exist, or the period has not begun yet"
    " or begins too long ago. I do not use another one instead.",
)


def word_refusal(reason: DeclineReason, *, russian: bool) -> str:
    return _join(*_DECLINED[reason], russian=russian)


def word_question_error(error: QuestionError | PeriodError, *, russian: bool) -> str:
    """Say what is not clear or not possible."""
    match error:
        case PartOfTimeError():
            return word_refusal(DeclineReason.PART_OF_THE_TIME, russian=russian)
        case SeveralPeriodsError():
            return _join(_SEVERAL_PERIODS, _PERIODS, russian=russian)
        case OwnLimitsError():
            return _join(_OWN_LIMITS, _ONLY_AVERAGE, russian=russian)
        case NotUnderstoodError(parts=parts):
            return _join(_quote(parts), _PERIODS, russian=russian)
        case _:
            return _join(_NO_SUCH_PERIOD, _PERIODS, russian=russian)


def _quote(parts: list[str]) -> _Text:
    shown = [
        part if len(part) <= _MAX_LENGTH else f"{part[:_MAX_LENGTH]}…"
        for part in parts[:_MAX_PARTS]
    ]
    russian = ", ".join(f"«{part}»" for part in shown)
    english = ", ".join(f'"{part}"' for part in shown)
    return (
        f"Не удалось понять, о каком времени вопрос: {russian}. Чтобы не дать значение"
        " за другой период, я его не привожу.",
        f"I could not understand which time you mean: {english}. I give no value,"
        " because it could be for another period.",
    )


def _join(*texts: _Text, russian: bool) -> str:
    return "".join(text[0 if russian else 1] for text in texts)
