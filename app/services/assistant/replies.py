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
_AVAILABLE: _Text = (
    " Пока я умею считать за один период только среднее и число всех измерений."
    " Спросите, например: «какой был средний сахар на прошлой неделе?» или «сколько"
    " измерений было вчера?»",
    " For now I can only calculate the average and the number of all measurements of"
    " one period. Ask, for example: what was my average glucose last week? Or: how many"
    " measurements were there yesterday?",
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
        _AVAILABLE,
    ),
    DeclineReason.SEVERAL_QUESTIONS: (
        (
            "Здесь несколько вопросов сразу, а ответить я могу только на один.",
            "These are several questions at once, and I can only answer one.",
        ),
        _AVAILABLE,
    ),
    DeclineReason.PART_OF_THE_TIME: (
        (
            "Отобрать данные по времени суток, дням недели, еде или занятиям нельзя, а"
            " значение за весь период было бы ответом на другой вопрос.",
            "Data cannot be selected by time of day, day of the week, meals or"
            " activities, and a value for the whole period would answer another"
            " question.",
        ),
        _AVAILABLE,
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
        _AVAILABLE,
    ),
    DeclineReason.OFF_TOPIC: (
        (
            "Этот вопрос не о ваших измерениях глюкозы.",
            "This question is not about your glucose measurements.",
        ),
        _AVAILABLE,
    ),
}
_SEVERAL_PERIODS: _Text = (
    "Ответить можно только про один период, и сравнить с другим пока нельзя.",
    "I can only answer about one period, and cannot compare it with another one yet.",
)
_OWN_LIMITS: _Text = (
    "Предел в вопросе пока учесть нельзя: ни сравнить с ним среднее, ни отобрать по"
    " нему измерения. Спросите без предела.",
    "A limit cannot be used yet, neither to compare an average with it nor to select"
    " measurements by it. Ask without one.",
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
            return _join(_OWN_LIMITS, _AVAILABLE, russian=russian)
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
