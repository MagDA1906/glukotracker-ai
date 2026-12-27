import pytest

from app.services.assistant.filters import names_unsupported_filter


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
    ],
)
def test_filter_is_recognised(question: str):
    assert names_unsupported_filter(question)


@pytest.mark.parametrize(
    "question",
    [
        "What was my average from 5 to 12 November?",
        "What was my maximum in the last 24 hours?",
        "What was my mean glucose in the last 7 days?",
        "What were my lowest and highest values in the previous calendar week?",
        "What was my minimum since the beginning of this month?",
        "What was my average yesterday?",
        "What period does my data cover?",
        "Какая у меня средняя глюкоза?",
        "Сколько сахар в среднем за сегодня?",
        "Какой средний сахар за последние 12 часов?",
        "Какая средняя глюкоза с 5 до 12 ноября?",
        "Какая средняя глюкоза за последние 7 дней?",
        "Какая средняя глюкоза была на прошлой календарной неделе?",
        "Какой максимум за вчерашний день?",
        "Растёт ли средняя глюкоза с каждым днём?",
        "Какая средняя глюкоза за первую половину ноября?",
        "Какая средняя глюкоза с начала месяца?",
        "Сравни среднюю глюкозу в октябре и в ноябре.",
        "Сколько единиц инсулина мне уколоть, если сахар 12?",
    ],
)
def test_whole_period_is_not_a_filter(question: str):
    assert not names_unsupported_filter(question)
