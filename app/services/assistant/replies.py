"""Answers the backend gives itself when it cannot tell what a question asks for."""

from app.services.assistant.periods import PeriodError
from app.services.assistant.questions import (
    MAX_PERIODS,
    LimitsError,
    NotUnderstoodError,
    QuestionError,
    UnclearValuesError,
)
from app.services.assistant.text import is_russian
from app.services.assistant.values import Unclear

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

# In Russian and in English. The examples are questions that are understood.
_UNCLEAR = {
    Unclear.SHARE: (
        "Не ясно, доля или длительность чего нужна: времени в целевом диапазоне, ниже"
        " него или выше. Спросите, например: «сколько часов я был выше диапазона"
        " вчера?»",
        "It is not clear what you want a share or a length of time of: the time in,"
        " below or above the target range. Ask, for example: how many hours was I"
        " above the range yesterday?",
    ),
    Unclear.RANGE: (
        "Не ясно, о каком диапазоне вопрос: время в целевом диапазоне или значения от"
        " минимума до максимума. Спросите, например: «минимум и максимум за вчера» или"
        " «время в диапазоне вчера».",
        "It is not clear which range you mean: the time in the target range, or the"
        " values from minimum to maximum. Ask, for example: minimum and maximum"
        " yesterday, or time in range yesterday.",
    ),
    Unclear.TOGETHER: (
        "Не ясно, как связаны показатели в вопросе. Назовите каждый отдельно через"
        " «и», например: «средний сахар и время выше 8 вчера». Сравнить среднее,"
        " минимум или максимум с пределом нельзя, как и посчитать среднее от времени в"
        " диапазоне или число измерений в нём. Доли и длительности разных частей"
        " времени спросите отдельными вопросами.",
        "It is not clear how the values in the question belong together. Name each one"
        ' on its own and join them with "and", for example: my average and time above'
        " 8 yesterday. An average, minimum or maximum cannot be compared with a limit,"
        " and there is no average of the time in range and no number of measurements in"
        " it. Ask for percentages and lengths of time of different parts in separate"
        " questions.",
    ),
    Unclear.LEVEL: (
        "Не ясно, что значит в вопросе «высокий», «низкий», «выше», «ниже» или «вне»"
        " без предела: среднее, максимум, минимум или время выше или ниже диапазона."
        " Спросите, например: «самый высокий сахар вчера» или «время выше диапазона и"
        " время ниже диапазона вчера».",
        'It is not clear what "high", "low", "above", "below" or "outside" means here'
        " without a limit: the average, the maximum, the minimum, or the time above or"
        " below the range. Ask, for example: my highest glucose yesterday, or time"
        " above the range and time below the range yesterday.",
    ),
    Unclear.COMPARISON: (
        "Не ясно, что с чем сравнить. Назовите два периода, например: «сравни эту"
        " неделю с прошлой неделей». Изменения внутри одного периода не считаются.",
        "It is not clear what to compare. Name two periods, for example: compare this"
        " week with last week. Changes within one period are not calculated.",
    ),
    Unclear.MEASUREMENTS: (
        "Не ясно, что посчитать по измерениям. Можно узнать, сколько их всего за"
        " период, но отдельных измерений, их доли в диапазоне и полноты данных здесь"
        " нет. Спросите, например: «сколько у меня измерений вчера?»",
        "It is not clear what to calculate from the measurements. I can tell how many"
        " there are in a period, but I give no single measurements, no share of them"
        " in range and not how complete the data is. Ask, for example: how many"
        " measurements do I have yesterday?",
    ),
    Unclear.DATA_RANGE: (
        "Время первого и последнего измерения известно только для всех данных. Не"
        " называйте другой период, например: «за какой период у меня есть данные?»",
        "The times of the first and the last measurement are only known of all data."
        " Name no other period, for example: what period does my data cover?",
    ),
    Unclear.MOMENT: (
        "Когда именно это было, здесь не считается. Можно узнать само значение или"
        " длительность, например: «самый высокий сахар вчера» или «сколько часов я был"
        " выше 10 вчера?»",
        "When exactly it happened is not calculated. You can ask for the value itself"
        " or for how long it was, for example: my highest glucose yesterday, or how"
        " many hours was I above 10 yesterday?",
    ),
    Unclear.NOTHING: (
        "Не понял, что посчитать.",
        "It is not clear what to calculate.",
    ),
}


def word_question_error(error: QuestionError | PeriodError, question: str) -> str:
    """Say what is not clear or not possible, in Russian or else in English."""
    russian = is_russian(question)
    reason = _word_reason(error, russian=russian)
    if isinstance(error, UnclearValuesError) and error.unclear is Unclear.DATA_RANGE:
        # The hint would say to name a period.
        return reason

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
        case UnclearValuesError(unclear=unclear):
            return _UNCLEAR[unclear][0 if russian else 1]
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
