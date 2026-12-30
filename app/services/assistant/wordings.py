"""The words an explanation may use for a value, and those it may not use at all.

Russian and English, in lower case. The spelling "е" stands for "ё" as well. The
vocabulary of questions is in vocabulary.py.
"""

import re

from app.services.assistant.facts import FactKind
from app.services.assistant.values import RangePart, Statistic

REFERENCE = re.compile(r"\{([a-z0-9_]+)\}")
SENTENCE = re.compile(r"[^.!?;\n]+")
# "*" and "`" are formatting, and the answer is plain text.
REPEATED_UNIT = re.compile(
    r"\{(?P<name>[a-z0-9_]+)\}"
    r"(?P<unit> ?(?:%|mmol/L|ммоль/л)| измерени\w+| measurements?)(?!\w)"
)
FORMATTING = re.compile(r"[*`]+|^ *#+ +", re.MULTILINE)


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


# --- What a value is called ---

# In place of {limits}, so that "between {limits}" can be found.
LIMITS_MARK = "\x01"
_OF_RANGE = (
    r"(?: (?:the|your|my|a|target|glucose|limits?|of|целев\w+|ваш\w+|мо\w+|эт\w+"
    r"|сво\w+|заданн\w+|предел\w+|границ\w+))*"
)
_RANGE = rf"{_OF_RANGE} (?:range|limits?|диапазон\w*|предел\w*|границ\w*|{LIMITS_MARK})"
_LABELS: dict[Statistic | RangePart | FactKind, str] = {
    Statistic.MEAN: r"average|mean|средн\w+",
    Statistic.MINIMUM: (
        r"minimum|minimal|min|lowest|миним\w+|сам\w+ низк\w+|наименьш\w+"
    ),
    Statistic.MAXIMUM: (
        r"maximum|maximal|max|highest|максим\w+|сам\w+ высок\w+|наибольш\w+"
    ),
    Statistic.MEASUREMENT_COUNT: (
        r"measurements?|readings?|измерени\w+|количеств\w+|числ[оау]"
    ),
    RangePart.IN_RANGE: (
        rf"(?:(?:with)?in|inside)(?:-range|{_RANGE})|(?:в|внутри){_RANGE}"
        rf"|(?:between|между) ?{LIMITS_MARK}"
    ),
    RangePart.BELOW_RANGE: rf"(?:below|ниже)(?:{_RANGE})?|under{_RANGE}",
    RangePart.ABOVE_RANGE: rf"(?:above|выше)(?:{_RANGE})?|over{_RANGE}",
    FactKind.COVERAGE: r"cover\w*|покры\w+|охват\w+",
}
LABEL_NAMES = list(_LABELS)
LABEL = re.compile(
    "|".join(
        rf"(?P<l{index}>(?<!\w)(?:{_LABELS[name]})(?!\w))"
        for index, name in enumerate(LABEL_NAMES)
    ),
    re.IGNORECASE,
)
SAYS_DATA = _words(r"data|measurements?|данн\w+|измерени\w+")
# "Above" alone names a part of the time only right next to its value.
BARE_SIDE = _words(r"above|below|выше|ниже")
SHORT_VERBS = (
    r"[\s:,(–—-]*(?:(?:was|were|is|for|it|that|about|была?|было|составил\w*)"
    r"[\s:,(–—-]*)*"
)
# Between a value and what it is called after it. "For {p1} you were in range for
# {p1_in_range_duration}" must not pass with both references swapped.
AFTER_VALUE = (
    r"[\s,)–—-]*(?:of the time[\s,–—-]*(?:(?:you|(?:your )?glucose) (?:was|were) )?"
    r"|времени[\s,–—-]*(?:вы (?:были|находились) )?)?"
    r"(?:(?:was|is|were|the|your|это|был[аио]?|ваш\w*)\s+)*"
)
CALLED_LIMITS = re.compile(
    r"(?:range|limits?|bounds?|between|within|диапазон\w*|предел\w*|границ\w*|между)"
    r"(?:\W+(?:of|is|are|was|were|at|set|to|with|the|target|range|glucose|limits?|от"
    r"|это|был|были|составля\w+|имеет|с|его|целев\w+|диапазон\w*|предел\w*"
    r"|границ\w*))*\W*$",
    re.IGNORECASE,
)
# What the dates of a period can follow besides its name.
BEFORE_DATES = _words(
    r"for|in|over|during|dates?|from|than|and|with|to|of|between|as"
    r"|за|дат\w*|в|с|со|чем|и|а|сколько|(?:period|период\w*)(?:[\s:]+(?:is|was|это))?"
)
PUNCTUATION = " ,:(–—-"
VERB_NEXT = re.compile(
    r"\s*(?:is|was|were|был\w*|составил\w*|это|[–—-])", re.IGNORECASE
)
OF_THE_TIME = re.compile(r"\s*(?:of the time|времени)(?!\w)", re.IGNORECASE)
# A glucose value never follows these, but a period does.
BEFORE_PERIOD = re.compile(r"(?<!\w)(?:for|in|during|over|за|в)\s*$", re.IGNORECASE)

# --- What only the backend may say ---

NUMBER_WORDS = _words(
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen"
    r"|(?:twen|thir|for|fif|six|seven|eigh|nine)ty(?:-\w+)?|hundreds?|thousands?"
    r"|half|halves|thirds?|quarters?|fifths?|tenths?|dozens?|double|triple|twice"
    r"|once|percentage points?"
    r"|ноль|нул\w+|один|одн(?:а|о|у|ой|ого|ому|им|их|и)|дв(?:а|е|ух|ум|умя|ое)"
    r"|тр(?:и|ех|ем|емя|ое)|четыр\w+|(?:пят|шест|сем|восем|девят|десят)(?:ь|и|ью)"
    r"|восьм\w+|\w+надцат\w+|(?:два|три)дцат\w+|сорок\w*|(?:пять|шесть|семь|восемь)десят"
    r"|девяност\w+|ст[оа]|сотн\w+|двести|\w+сот|тысяч\w*|половин\w*|трет[ьи]\w*|треть"
    r"|четверт\w*|полтор\w+|дюжин\w*|вдвое|втрое|дважды|трижды"
)
REPEATED_LIMIT = re.compile(
    r"(?<!\w)(?:above|below|over|under|than|between|from|выше|ниже|больше|меньше|чем"
    r"|между|от) \d",
    re.IGNORECASE,
)
UNIT_SIGNS = re.compile(r"[%‰½⅓¼¾⅔°]|(?<!\w)(?:mmol|ммоль|п\. ?п)", re.IGNORECASE)
UNIT_AFTER_VALUE = re.compile(
    r"\s*(?:percent|процент|points|hours?|minutes?|час(?!т)|минут|h\b|ч\b)",
    re.IGNORECASE,
)

# After the known periods are left out. Not "часть".
OTHER_TIMES = _words(
    r"january|february|march|april|june|july|august|september|october|november"
    r"|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|week\w*|month\w*|year\w*"
    r"|yesterday\w*|today\w*|tomorrow|tonight|days?|daily|day-?time|hour\w*|minutes?"
    r"|mornings?|nights?|overnight|evenings?|afternoons?|spring|summer|autumn|winter"
    r"|recent\w*|earlier|ago|decades?|centur\w+"
    r"|(?:январ|феврал|март|апрел|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*"
    r"|ма[йяе]|маем|майск\w+|недел\w+|месяц\w*|месячн\w+|год(?:а|у|ы|ов|ом|е)?|лет"
    r"|годов\w+|день|дн(?:я|е|ю|и|ей|ем|ям|ями|ях)|дневн\w+|сут(?:ки|ок|кам|ками|ках)"
    r"|суточн\w+|ежедневн\w+|час(?!т)\w*|минут\w*|вчера\w*|сегодня\w*|завтра\w*"
    r"|позавчера|понедельник\w*|вторник\w*|сред[уы]|четверг\w*|пятниц\w*|суббот\w*"
    r"|воскресен\w*|выходн\w+|будн\w+|утр\w+|ноч\w+|вечер\w*|зим\w+|весн\w+|летом"
    r"|осен\w+|недавн\w+|раньше|ранее|назад|полгода|квартал\w*"
)

DIRECTIONS = _words(
    r"differ\w*|higher|lower|more|less|fewer|greater|larger|smaller|longer|shorter"
    r"|better|worse|(?:in|de)creas\w+|r[io]se|risen|rising|f[ae]ll|fallen|falling"
    r"|drop\w*|gr[eo]w\w*|improv\w+|declin\w+|reduc\w+|gain\w*|chang\w+|unchanged"
    r"|same|equal(?:ly)?|similar\w*|identical\w*|constant\w*|exceed\w*|surpass\w*|up|down"
    r"|разниц\w*|различ\w+|отлич\w+|больше|меньше|более|менее|больш(?:ий|ая|ое|ей)"
    r"|меньш(?:ий|ая|ее|ей)|лучше|хуже|длиннее|дольше|короче|чаще|реже"
    r"|(?:вы|под|воз)?рос(?:л\w*|т\w*)?|вырас\w+|возраст\w+|подня\w+|повыс\w+|повыш\w+"
    r"|пониз\w+|пониж\w+|сниз\w+|сниж\w+|упал\w*|увелич\w+|уменьш\w+|улучш\w+|ухудш\w+"
    r"|измен\w+|менял\w*|превы\w+|прирост\w*|одинаков\w+|столько|равны|наравне"
    r"|так(?:ой|ое) же|та(?:кая|ким) же|тот же|то же"
)
AMOUNTS = _words(
    r"most|mostly|majority|minority|almost|nearly|always|entire\w*|whole|largely"
    r"|mainly|rarely|often|frequent\w*|slight\w*|significant\w*|much|many|little"
    r"|every\w*|each|all|any|constantly|consistently|continuously|throughout|considerabl\w+|substantial\w*|roughly|approximately|around"
    r"|at (?:least|most)|большинств\w+|больш(?:ую|ей) част\w+|почти|всегда|полностью"
    r"|целиком|в основном|редк\w+|част(?:о|ый|ые)|немног\w*|мног\w+|значительн\w+"
    r"|все|всех|кажд\w+|люб(?:ой|ая|ое|ые)|постоянно|непрерывно|существенн\w+|намного|гораздо|чуть|слегка|примерно|приблизительно"
    r"|около|преимущественно"
)
ALL_THE_TIME = re.compile(
    r"(?<!\w)(?<!for )(?<!in )(?<!over )all (?:of )?the time(?!\w)"
    r"|(?<!\w)(?<!за )все время(?!\w)",
    re.IGNORECASE,
)
YES_OR_NO = re.compile(
    r"^\W*(?:yes|no|yeah|nope|indeed|correct|да|нет|верно|действительно|так и есть)"
    r"(?!\w)",
    re.IGNORECASE,
)
THAN = _words(r"than|чем")
# What a value is compared with stands after these words.
_COMPARED = r"(?:than|as|compar\w+ (?:to|with)|чем|сколько|(?:по )?сравнени\w+ с)"
COMPARED_NEXT = re.compile(
    rf"(?<!\w){_COMPARED}(?:\W+(?:was|were|in|it|the|for|за|в|во|на|это|было))*\W*$",
    re.IGNORECASE,
)

# Nor is it a percentage of the measurements.
_PERIOD_WORDS = (
    r"(?:(?:the|this|that|entire|whole|full|all|your|my|всего|этого|данного|целого|всех"
    r"|ваших|моих)\s+)*"
    r"(?:period|month|week|year|day|measurements|readings|values|периода|месяца|недели"
    r"|года|дня|суток|измерений|показаний|значений)"
)
# "Of November" is a name, so it has a mark there.
PERIOD_MARK = "\x02"
OF_PERIOD = re.compile(
    rf"\s*(?:(?:of\s+)?{_PERIOD_WORDS}(?!\w)|{PERIOD_MARK})", re.IGNORECASE
)
COVERED_PERIOD = re.compile(
    r"\s*(?:of\s+(?:the|this|that)\s+(?:period|month|week|year|day)"
    r"|(?:(?:всего|этого|данного|всей|этой|данной)\s+)?"
    r"(?:периода|месяца|недели|года|дня))(?!\w)",
    re.IGNORECASE,
)
SHARE_OF_PERIOD = re.compile(
    r"(?<!\w)(?:percent(?:age)?|share|part|proportion|fraction|процент\w*|дол[яиюей]+"
    rf"|част[ьи]ю?){OF_PERIOD.pattern}",
    re.IGNORECASE,
)
WITH_PREPOSITION = re.compile(
    r"(?:в|за|с|со|на|по|in|for|during|over|within|throughout|on)\s", re.IGNORECASE
)

CLAIMS = _words(
    # Reasons and guesses.
    r"because|due to|owing to|since|caus\w+|reasons?|results? (?:of|from|in)|thanks to"
    r"|therefore|thus|hence|consequently|led to|leads? to|explain\w*|attribut\w+"
    r"|probabl\w+|likely|possibl\w+|perhaps|maybe|may|might|could|seem\w*|appear\w*"
    r"|suggest\w*|indicat\w+|impl(?:y|ies|ied)|means|reflect\w*|show(?:s|ing) that"
    r"|expect\w*|predict\w*|trend\w*|tend\w*|after (?:meals?|eating|exercise)"
    r"|из-за|благодаря|потому|поэтому|так как|поскольку|вследствие|ввиду|причин\w*"
    r"|вызва\w+|связан\w*|привел\w*|приводит|обусловлен\w*|объясня\w+|вероятн\w+"
    r"|возможн\w+|мог(?:ла|ло|ли|ут)?|может|видимо|похоже|кажется|следовательно"
    r"|значит|означает|говорит о|свидетельств\w+|указыва\w+|тенденци\w+|тренд\w*"
    # Judgements.
    r"|good|bad|(?<!as )well|great|excellent|poor\w*|normal\w*|healthy|unhealthy"
    r"|ideal\w*|optimal\w*|stable|unstable|stability|concern\w*|worr\w+|danger\w*|risk\w*|safe"
    r"|high|low|elevated|control\w*|success\w*|unfortunately|fortunately|important\w*"
    r"|notabl\w+|remarkabl\w+|congratulations|fine|ok(?:ay)?"
    r"|хорош\w*|плох\w*|отличн\w+|прекрасн\w+|нормальн\w+|норм[аеуы]|здоров\w+"
    r"|идеальн\w+|оптимальн\w+|стабильн\w+|опасн\w+|тревож\w+|риск\w*|безопасн\w+"
    r"|высок\w+|низк\w+|контрол\w+|успе[хш]\w*|к сожалению|к счастью|важно|поздравля\w+"
    r"|удовлетворительн\w+|впечатля\w+|молод(?:ец|цы)"
    # Diagnosis and advice.
    r"|diabet\w*|hypo\w*|hyper\w*|insulin\w*|dos(?:e|es|age)|doctor\w*|physician\w*"
    r"|should|must|need\w*|recommend\w*|advi[sc]\w+|consult\w*|treat\w*|medic\w+|diet\w*"
    r"|exercis\w+|try|consider\w*|please|symptom\w*|condition\w*|ensure|keep|avoid"
    r"|диабет\w*|гипо\w*|гипер\w*|инсулин\w*|доз\w+|врач\w*|доктор\w*|следует|должн\w+"
    r"|нужно|надо|необходимо|рекоменд\w+|совет\w+|стоит|лечен\w+|лекарств\w*|питани\w+"
    r"|диет\w*|обрати\w+|обраща\w+|старайтесь|попробуйте|пожалуйста|симптом\w*|избегайте"
)
NEGATIONS = _words(
    r"not|\w+n't|no|none|never|nor|neither|without|не|ни|нет|никогда|без"
)

LETTER = re.compile(r"[^\W\d_]")
CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
LATIN = re.compile(r"[a-z]", re.IGNORECASE)


# --- The periods an answer names ---

RUSSIAN_MONTHS = [
    re.compile(rf"(?:(?:в|за|с|со|на) )?(?:{stem})(?!\w)", re.IGNORECASE)
    for stem in (
        r"январ\w+",
        r"феврал\w+",
        r"март\w*",
        r"апрел\w+",
        r"ма[йяюе]|маем",
        r"июн\w+",
        r"июл\w+",
        r"август\w*",
        r"сентябр\w+",
        r"октябр\w+",
        r"ноябр\w+",
        r"декабр\w+",
    )
]
# Any case, such as «данные прошлой недели», which no question needs.
RUSSIAN_CALENDAR = re.compile(
    r"(?:(?:в|за|с|со|на) )?(?P<which>эт|текущ|прошл|предыдущ)\w+ (?:календарн\w+ )?"
    r"(?P<unit>недел|месяц|год)\w*(?!\w)",
    re.IGNORECASE,
)
ALL_DATA = re.compile(
    r"(?:(?:in|for|over|across|during|of) )?all (?:of )?(?:the |my |your )*"
    r"(?:data|measurements)(?!\w)"
    r"|(?:(?:за|по|во) )?все[мх]? (?:(?:ваш|мо|имеющ)\w+ )?данны\w+",
    re.IGNORECASE,
)
UNIT_NAMES = {"недел": "week", "месяц": "month", "год": "year"}
