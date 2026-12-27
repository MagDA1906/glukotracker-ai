import pytest

from app.services.assistant.filters import (
    names_unsupported_filter,
    refuses_without_numbers,
)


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
    ],
)
def test_whole_period_is_not_a_filter(question: str):
    assert not names_unsupported_filter(question)


STATISTICS = {"mean": 7.4, "minimum": 4.0, "maximum": 11.8, "measurement_count": 672}


@pytest.mark.parametrize(
    ("answer", "refused"),
    [
        ("Фильтр по дням недели не поддерживается.", True),
        ("This filter isn't supported, only whole periods are.", True),
        ("I cannot filter by that. Your data starts on 20 September 2026.", True),
        # The values belong to the answer, although a part of it is a refusal.
        ("The mean was 7.4 mmol/L. Time in range is not supported.", False),
        ("Минимум 4 ммоль/л. Время в диапазоне не поддерживается.", False),
        ("Максимум 11,8 ммоль/л. Время в диапазоне не поддерживается.", False),
        ("Нельзя отобрать данные по ночам.", True),
        ("Среднее за ночь не может быть рассчитано.", True),
        ("Данные по ночам недоступны.", True),
        ("Данные по ночам не доступны.", True),
        ("Data for nights is not available.", True),
        ("Data for nights isn't available.", True),
        ("Selecting nights is not possible.", True),
        ("I could not select nights.", True),
        ("I couldn't select nights.", True),
        # A wrong value must stay next to the result that shows the right one.
        ("The mean was 9.9 mmol/L.", False),
        ("Среднее 9,9 ммоль/л. Нельзя менять лечение без врача.", False),
        ("Glucose was higher in November than in October.", False),
    ],
)
def test_refusal_without_the_numbers_of_a_result(answer: str, refused: bool):
    assert refuses_without_numbers(answer, STATISTICS) is refused


@pytest.mark.parametrize(
    ("answer", "refused"),
    [
        ("It rose by 1.7 mmol/L. Percentages are not supported.", False),
        ("Выше на **1** ммоль/л. Проценты не поддерживаются.", False),
        ("Percentages are not supported.", True),
        # Days are not differences.
        ("Not supported. I only have whole periods, 1 to 31 October.", True),
        ("Не поддерживается. Есть данные с 01.10.2026 и с 1.7.2026.", True),
        ("Не поддерживается. Есть данные с 01.10.", True),
        ("Not supported. The day 672 is not a count.", True),
        ("Not supported. The period has 672 measurements.", False),
        ("Not supported. There are 672 glucose measurements.", False),
        ("Not supported. The period has 1,672 measurements.", True),
        ("Не поддерживается. Количество измерений: 672.", False),
        ("Не поддерживается. Измерений было 672.", False),
        ("Percentages are not supported. The difference is 1.70 mmol/L.", False),
        ("Не поддерживается. Есть данные о 672\u00a0измерениях.", False),
        ("Не поддерживается. Количество измерений (672).", False),
    ],
)
def test_difference_belongs_to_the_statistics(answer: str, refused: bool):
    comparison = {
        "mean": {"difference": 1.7},
        "minimum": {"difference": 0.0},
        "maximum": {"difference": 1.0},
    }

    assert refuses_without_numbers(answer, STATISTICS, [comparison]) is refused


@pytest.mark.parametrize(
    "answer",
    [
        "I cannot give an average for yesterday: there is not enough data.",
        "Не могу назвать среднюю глюкозу за вчера: недостаточно данных.",
    ],
)
def test_missing_data_is_not_a_refusal(answer: str):
    result = {"measurement_count": 2, "insufficient_data": True}

    assert not refuses_without_numbers(answer, result)
