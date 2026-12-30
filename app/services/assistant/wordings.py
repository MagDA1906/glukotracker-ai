"""The words an explanation may use for a value, and those it may not use at all.

Russian and English, in lower case. The spelling "е" stands for "ё" as well. The
vocabulary of questions is in vocabulary.py.
"""

import re
from enum import Enum, auto

from app.services.assistant.vocabulary import words as _words


class ValueName(Enum):
    """What a value can be called, also one that is not there and must not be named."""

    AVERAGE = auto()
    MINIMUM = auto()
    MAXIMUM = auto()
    MEASUREMENT_COUNT = auto()
    IN_RANGE = auto()
    BELOW_RANGE = auto()
    ABOVE_RANGE = auto()
    COVERAGE = auto()


REFERENCE = re.compile(r"\{([a-z0-9_]+)\}")
SENTENCE = re.compile(r"[^.!?;\n]+")
CLAUSE = re.compile(r"[^,–—]+")


def _only(words: str) -> re.Pattern[str]:
    """Match a text of these words alone.

    No repetition inside another one: that would take exponential time.
    """
    return re.compile(rf"(?:[\s,:()–—-]|(?<!\w)(?:{words})(?!\w))*", re.IGNORECASE)


# --- What a value is called ---

_OF_RANGE = (
    r"(?: (?:the|your|my|a|target|glucose|limits?|of|целев\w+|ваш\w+|мо\w+|эт\w+"
    r"|сво\w+|заданн\w+|предел\w+|границ\w+))*"
)
_RANGE = rf"{_OF_RANGE} (?:range|limits?|target|диапазон\w*|предел\w*|границ\w*)"
_LABELS: dict[ValueName, str] = {
    ValueName.AVERAGE: r"average|mean|средн\w+",
    ValueName.MINIMUM: (
        r"minimum|minimal|min|lowest|миним\w+|сам\w+ низк\w+|наименьш\w+"
    ),
    ValueName.MAXIMUM: (
        r"maximum|maximal|max|highest|peak\w*"
        r"|пик\w*|максим\w+|сам\w+ высок\w+|наибольш\w+"
    ),
    ValueName.MEASUREMENT_COUNT: (
        r"measurements?|readings?|измерени\w+|количеств\w+|числ[оау]"
    ),
    ValueName.IN_RANGE: (
        rf"(?:(?:with)?in|inside)(?:-range|{_RANGE})|(?:в|внутри){_RANGE}"
    ),
    ValueName.BELOW_RANGE: rf"(?:below|ниже)(?:{_RANGE}| it| него)?|under{_RANGE}",
    ValueName.ABOVE_RANGE: rf"(?:above|выше)(?:{_RANGE}| it| него)?|over{_RANGE}",
    ValueName.COVERAGE: (
        r"cover\w*|покры\w+|охват\w+|data (?:is|are|was|were) (?:only )?available"
    ),
}
LABEL_NAMES = list(_LABELS)
LABEL = re.compile(
    "|".join(
        rf"(?P<l{index}>(?<!\w)(?:{_LABELS[name]})(?!\w))"
        for index, name in enumerate(LABEL_NAMES)
    ),
    re.IGNORECASE,
)
# Between a value and what it is called after it.
AFTER_VALUE = re.compile(
    r"[\s,)–—-]*(?:of the time[\s,–—-]*(?:(?:you|(?:your )?glucose) (?:was|were) )?"
    r"|времени[\s,–—-]*(?:вы (?:были|находились) )?)?"
    r"(?:of the (?:period|month|week|year|day) )?"
    r"(?:(?:was|is|were|the|your|это|был[аио]?|ваш\w*)\s+)*",
    re.IGNORECASE,
)
# Below and above together.
OUTSIDE = _words(r"outside|out of|вне|за пределами")
# Between two values of the same kind, the second one needs no name. Any other word
# could be a wrong one: "the peak was {average}".
_CONTINUING = (
    r"a|an|the|this|that|these|it|its|they|which|when|where|then"
    r"|there|is|are|was|were|has|had|have|you|your|i|in|for|at|with|and|while|but"
    r"|only|value|figure|number|share|percentage|time|level|glucose|result|than|as"
    r"|compared|to|total|of|recorded|taken|made|data|recordings?"
    r"|эт(?:о|от|а|и)|то|та|тот|он[оаи]?|котор\w+|когда|где|тогда|там|был[аои]?"
    r"|состав\w+|равн\w+|у|вас|вы|ваш\w*|мы|и|а|но|же|при|этом|в|за|на|с|со|чем"
    r"|сколько|по|сравнению|только|показател\w+|значени\w+|дол[яюие]|процент\w*"
    r"|врем\w+|уров\w+|глюкоз\w+|сахар\w*|всего|есть|имеется|сделан\w*"
    r"|записан\w*|данны[ехм]\w*"
)
CONTINUES = _only(_CONTINUING)
# What can stand after a value or without one, besides names. Everything else there is
# an addition of the model: "the average was {average}, a sign of".
ADDS_NOTHING = _only(
    rf"{_CONTINUING}|period|week|month|year|day|covered|covers?|by|so|also|shows?"
    r"|calculat\w+|respectively|overall|summary|comparison|target|range|limits?"
    r"|период\w*|недел\w+|месяц\w*|год\w*|дн\w+|также|чтобы|что|для|расчет\w*"
    r"|рассчит\w+|соответственно|итог\w*|сравнен\w+|целев\w+|диапазон\w*"
    r"|предел\w*|границ\w*|показыва\w+|уже|из|об|о"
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
    r"|once|percentage points?|first|second|fourth|sixth|seventh|eighth|ninth"
    r"|eleventh|twelfth|\w+(?:teen|tie)th|several|couple|(?<!too )few"
    r"|ноль|нул\w+|один|одн(?:а|о|у|ой|ого|ому|им|их|и)|дв(?:а|е|ух|ум|умя|ое)"
    r"|тр(?:и|ех|ем|емя|ое)|четыр\w+|(?:пят|шест|сем|восем|девят|десят)(?:ь|и|ью)"
    r"|перв\w+|втор(?:ой|ая|ое|ого|ому|ым|ом|ую)|(?:пят|шест|седьм|девят|десят)"
    r"(?:ый|ой|ая|ое|ого|ому|ым|ом|ую|ых|ые)|нескольк\w+|пар[аеу]|десятк\w+"
    r"|восьм\w+|\w+надцат\w+|(?:два|три)дцат\w+|сорок\w*|(?:пять|шесть|семь|восемь)десят"
    r"|девяност\w+|ст[оа]|сотн\w+|двести|\w+сот|тысяч\w*|половин\w*|трет[ьи]\w*|треть"
    r"|четверт\w*|полтор\w+|дюжин\w*|вдвое|втрое|дважды|трижды"
)
UNIT_SIGNS = re.compile(r"[%‰½⅓¼¾⅔°]|(?<!\w)(?:mmol|ммоль|п\. ?п)", re.IGNORECASE)
UNIT_AFTER_VALUE = re.compile(
    r"\s*(?:percent|процент|points|hours?|minutes?|час(?!т)|минут|h\b|ч\b)",
    re.IGNORECASE,
)

DIRECTIONS = _words(
    r"than|чем|differ\w*|higher|lower|more|less|fewer|greater|larger|smaller|longer|shorter"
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
    r"|complete\w*|full\w*|partial\w*|incomplete"
    r"|at (?:least|most)|большинств\w+|больш(?:ую|ей) част\w+|почти|всегда|полностью"
    r"|целиком|в основном|редк\w+|част(?:о|ый|ые)|немног\w*|мног\w+|значительн\w+"
    r"|все|всех|кажд\w+|люб(?:ой|ая|ое|ые)|постоянно|непрерывно|существенн\w+|намного|гораздо|чуть|слегка|примерно|приблизительно"
    r"|около|преимущественно|полн(?:ый|ая|ое|ые|ых|ого|ой)|неполн\w+|частичн\w+"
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
COVERED_PERIOD = re.compile(
    r"\s*(?:of\s+(?:the|this|that)\s+(?:whole\s+|entire\s+|full\s+)?"
    r"(?:period|month|week|year|day|night)"
    r"|(?:(?:всего|этого|данного|всей|этой|данной)\s+)?"
    r"(?:периода|месяца|недели|года|дня|ночи))(?!\w)",
    re.IGNORECASE,
)
CLAIMS = _words(
    # Reasons and guesses.
    r"because|due to|owing to|since|caus\w+|reasons?|results? (?:of|from|in)|thanks to"
    r"|therefore|thus|hence|consequently|led to|leads? to|explain\w*|attribut\w+"
    r"|probabl\w+|likely|possibl\w+|perhaps|maybe|may|might|could|seem\w*|appear\w*"
    r"|suggest\w*|indicat\w+|impl(?:y|ies|ied)|means|reflect\w*|show(?:s|ing) that"
    r"|result(?:ed|ing)|driven|triggered|thereby|stress\w*|meals?|sleep\w*|food"
    r"|expect\w*|predict\w*|trend\w*|tend\w*|after (?:meals?|eating|exercise)"
    r"|из-за|благодаря|потому|поэтому|так как|поскольку|вследствие|ввиду|причин\w*"
    r"|вызва\w+|связан\w*|привел\w*|приводит|обусловлен\w*|объясня\w+|вероятн\w+"
    r"|возможн\w+|мог(?:ла|ло|ли|ут)?|может|видимо|похоже|кажется|следовательно"
    r"|за счет|в результате|на фоне|в связи|из за|привод\w+|влия\w+|стресс\w*"
    r"|значит|означает|говорит о|свидетельств\w+|указыва\w+|тенденци\w+|тренд\w*"
    # Judgements.
    r"|abnormal\w*|(?:un)?acceptabl\w+|(?:un|sub)\w*optimal\w*|typical\w*|meets?"
    r"|goals?|satisf\w+|adequate\w*|inadequate\w*|reassuring|alarming|unusual\w*"
    r"|good|bad|(?<!as )well|great|excellent|poor\w*|normal\w*|healthy|unhealthy"
    r"|ideal\w*|optimal\w*|stable|unstable|stability|concern\w*|worr\w+|danger\w*|risk\w*|safe"
    r"|high|low|elevated|control\w*|success\w*|unfortunately|fortunately|important\w*"
    r"|notabl\w+|remarkabl\w+|congratulations|fine|ok(?:ay)?"
    r"|(?:не)?(?:плох\w*|хорош\w*|нормальн\w+|здоров\w+)|ненорм\w+|типичн\w+"
    r"|(?:не)?(?:допустим|приемлем|удовлетворительн)\w+|соответству\w+|цел[ьи]"
    r"|хорош\w*|плох\w*|отличн\w+|прекрасн\w+|нормальн\w+|норм[аеуы]|здоров\w+"
    r"|идеальн\w+|оптимальн\w+|стабильн\w+|опасн\w+|тревож\w+|риск\w*|безопасн\w+"
    r"|высок\w+|низк\w+|контрол\w+|успе[хш]\w*|к сожалению|к счастью|важно|поздравля\w+"
    r"|удовлетворительн\w+|впечатля\w+|молод(?:ец|цы)"
    # Diagnosis and advice.
    r"|(?:pre)?-?diabet\w*|hypo\w*|hyper\w*|insulin\w*|dos(?:e|es|age)|doctor\w*|physician\w*"
    r"|should|must|need\w*|recommend\w*|advi[sc]\w+|consult\w*|treat\w*|medic\w+|diet\w*"
    r"|exercis\w+|try|consider\w*|please|symptom\w*|condition\w*|ensure|keep|avoid"
    r"|(?:пред?)?диабет\w*|гипо\w*|гипер\w*|инсулин\w*|доз\w+|врач\w*|доктор\w*|следует|должн\w+"
    r"|нужно|надо|необходимо|рекоменд\w+|совет\w+|стоит|лечен\w+|лекарств\w*|питани\w+"
    r"|диет\w*|обрати\w+|обраща\w+|старайтесь|попробуйте|пожалуйста|симптом\w*|избегайте"
)
NEGATIONS = _words(
    r"not|\w+n't|cannot|no|none|never|nor|neither|without|gaps?|fail\w*|lack\w*"
    r"|missing|absent|absence|uncovered|unavailable|insufficient\w*|sufficient\w*"
    r"|enough|scarce|не|ни|нет|никогда|без|пробел\w*|отсутств\w+|пропуск\w*"
    r"|пропущен\w*|недоста\w+|достаточн\w+|нехватк\w+|мало"
)
# The only reason that a fact states, and what it is a reason for.
TOO_FEW_REASON = _words(
    r"(?:because|since|as|так как|потому что|поскольку)"
    r"(?= (?:there (?:are|were|is|was) |было |в )?"
    r"(?:only )?(?:too few|not enough|insufficient|слишком мало|недостаточно))"
    r"|(?:due to|из-за)"
    r"(?= (?:the )?(?:too few|insufficient|a lack|недостаточн|нехватк|слишком мал))"
    r"|could(?= not)|(?<=не )(?:может|могут|мог(?:ло|ла|ли)?)"
)

LETTER = re.compile(r"[^\W\d_]")
LATIN = re.compile(r"[a-z]", re.IGNORECASE)
# Other languages in the same letters. The model answered in French at times.
FOREIGN = _words(
    r"der|das|und|sie|ihre?|haben|ist|mit|durchschnitt\w*|le|les|et|votre|vos|était"
    r"|est|dans|moyenne|el|los|las|su|sus|fue|promedio|della?|il|è|foi|sua|média"
)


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
