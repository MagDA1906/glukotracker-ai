import pytest

from app.services.assistant.questions import (
    PartOfTimeError,
    QuestionError,
    read_period,
)


def is_about_a_part(question: str) -> bool:
    try:
        read_period(question)
    except PartOfTimeError:
        return True
    except QuestionError:
        # Such as a comparison, which is declined for another reason.
        return False
    return False


@pytest.mark.parametrize(
    "question",
    [
        "What was my average at night last month?",
        "How high was I overnight?",
        "Was I higher in the EVENINGS than usual in October?",
        "What was my minimum between 8 and 10 am in November?",
        "What was my average after meals?",
        "What is my average on Mondays?",
        "How high was I on weekdays this month?",
        "Какая средняя глюкоза была по выходным в прошлом месяце?",
        "Какой у меня сахар по утрам?",
        "Сравни ночь и день за вчера.",
        "Какой максимум был днём?",
        "Какой максимум был после еды на прошлой неделе?",
        "Какая средняя глюкоза с 22:00 до 6:00 за последние 7 дней?",
        "Какой минимум был с 8 до 10 часов?",
        "Сравни будни и выходные за ноябрь.",
        "Какая средняя глюкоза по средам?",
        "Какой минимум был по пятницам?",
        "Какая средняя глюкоза по рабочим дням?",
        "How high was I at dawn last week?",
        "Какой максимум был после полуночи?",
        "Какая средняя глюкоза во второй половине дня?",
        "Какой минимум был в дневное время?",
        "Какой максимум был после приёма пищи?",
        "At what time of day is my glucose highest?",
        "Which day of the week is my worst?",
        "What was my average during sleep?",
        "What was my post-meal maximum in October?",
        "What was my average before bed last week?",
        "What was my average on Sat and Sun?",
        "В какое время суток у меня самый высокий сахар?",
        "Покажи среднюю глюкозу по дням недели.",
        "Какой минимум был во сне?",
        "Какая средняя глюкоза на голодный желудок?",
        "Какой максимум был между 8 и 10 часами?",
        "Какая средняя глюкоза после 18 часов?",
        "Какая средняя глюкоза в сб и вс?",
        "Good evening! What was my average at night?",
        "What was my average after workouts in October?",
        "How low was I while exercising last week?",
        "Какой минимум был после тренировок в прошлом месяце?",
        "What was my maximum at work last month?",
        "Какой максимум был в прошлом месяце, пока я был на работе?",
        "Какой максимум был в прошлом месяце, пока я спал?",
        "Какой минимум был в октябре, пока спал?",
        "Какой минимум был в октябре, когда я крепко спала?",
        "Был ли сахар высоким днём в ноябре?",
        "At 8 am I was low last month, what was the average?",
        "What was my average during work last week?",
    ],
)
def test_filter_is_recognised(question: str):
    assert is_about_a_part(question)


@pytest.mark.parametrize(
    "question",
    [
        "What was my average from 5 to 12 November?",
        "What was my maximum in the last 24 hours?",
        "What was my mean glucose in the last 7 days?",
        "What were my lowest and highest values in the previous calendar week?",
        "What was my minimum since the beginning of this month?",
        "What was my average yesterday?",
        "What was my average over the last 2 months?",
        "What was my maximum last year?",
        "Какой минимум за последние 3 часа?",
        "Какая средняя глюкоза за последние 2 недели?",
        "Сравни этот год с прошлым годом.",
        "Какая средняя глюкоза за 2025 год?",
        "What period does my data cover?",
        "Какая у меня средняя глюкоза?",
        "Сколько сахар в среднем за сегодня?",
        "Какой средний сахар за последние 12 часов?",
        "Какая средняя глюкоза с 5 до 12 ноября?",
        "Какая средняя глюкоза за последние 7 дней?",
        "Какая средняя глюкоза была на прошлой календарной неделе?",
        "Какой максимум за вчерашний день?",
        "Good morning! What was my average last month?",
        "Добрый вечер! Какая средняя глюкоза за ноябрь?",
        "Доброе утро, какой минимум был вчера?",
        "Сравни вчерашний день с предыдущим днём.",
        "Сравни вчерашний день с сегодняшним днём.",
        "In 2025 am I better than in 2026?",
        "Сахар спал за последнюю неделю?",
        "Спал ли сахар за последнюю неделю?",
        "Растёт ли средняя глюкоза с каждым днём?",
        "Какая средняя глюкоза за первую половину ноября?",
        "Какая средняя глюкоза с начала месяца?",
        "Сравни среднюю глюкозу в октябре и в ноябре.",
        "Сколько единиц инсулина мне уколоть, если сахар 12?",
        "How many hours was I in range yesterday?",
        "How long was I between 4 and 8 mmol/L last week?",
        "Сколько часов я был в диапазоне за последние 24 часа?",
        "Какую часть времени сахар был от 4 до 8 на прошлой неделе?",
    ],
)
def test_whole_period_is_not_a_filter(question: str):
    assert not is_about_a_part(question)
