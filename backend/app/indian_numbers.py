"""Read an unambiguous whole-rupee amount from English, Hindi/Hinglish or Tamil."""

import re
import unicodedata
from decimal import Decimal

from app.number_words import EN_SMALL, HI_SMALL, tamil_number_text


def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    digits = (str(unicodedata.decimal(c)) if c.isdecimal() else c for c in folded)
    return " ".join("".join(digits).split())


_SMALL = {}
for words in (
    " ".join(EN_SMALL),
    "shunya ek do teen chaar paanch chhah saat aath nau das gyarah baarah terah chaudah pandrah solah satrah atharah unnis bees ikkees baais teis chaubees pachchees chhabbees sattaais atthaais untees tees ikatees battees taintees chauntees paintees chhattees saintees adtees unataalees chaalees ikataalees bayaalees taintaalees chavaalees paintaalees chhiyaalees saintaalees adtaalees unchaas pachaas ikyaavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan unsath saath iksath baasath tirsath chaunsath painsath chhiyaasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athahattar unyaasi assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi sattaasi atthaasi navaasi nabbe ikyaanve baanve tiraanve chauraanve pachaanve chhiyaanve sattaanve atthaanve ninyaanve",
    " ".join(HI_SMALL),
):
    _SMALL.update({word: i for i, word in enumerate(words.split())})
_SMALL.update(dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10))))
_SMALL.update({
    "char": 4, "panch": 5, "पांच": 5, "chhe": 6, "छः": 6, "छह": 6, "sat": 7, "atth": 8,
    "gyaarah": 11, "barah": 12, "bara": 12, "pandhra": 15, "pandra": 15, "pandara": 15,
    "पन्द्रह": 15, "bis": 20,
    "chalis": 40, "chaalis": 40, "pachas": 50, "sath": 60, "nabey": 90, "dedh": 1.5, "डेढ़": 1.5,
    "dhai": 2.5, "ढाई": 2.5,
})
_HUNDRED = {"hundred", "hundreds", "sau", "सौ"}
_SCALES = {
    **dict.fromkeys("thousand thousands hazaar hajar hazar hajaar हजार हज़ार हाजार k".split(), 1_000),
    **dict.fromkeys("lakh lakhs lac lacs laakh लाख l".split(), 100_000),
    **dict.fromkeys("million millions".split(), 1_000_000),
    **dict.fromkeys("crore crores karod karor करोड़ करोड cr".split(), 10_000_000),
}
_JOINS = {"and", "aur", "और"}
_TENS = set("twenty thirty forty fifty sixty seventy eighty ninety".split())
_TOKEN = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?|[a-z]+|[\u0900-\u0963\u0971-\u097f]+|[\u0b80-\u0bff]+|[^\s]")
_DURATION_UNITS = {
    "month": ("month", "months", "mahina", "mahine", "maheene", "महीना", "महीने", "महीनों", "माह", "மாதம்", "மாதங்கள்"),
    "year": ("year", "years", "saal", "साल", "वर्ष", "ஆண்டு", "ஆண்டுகள்", "வருடம்"),
    "week": ("week", "weeks", "hafte", "हफ्ते", "हफ़्ते", "வாரம்", "வாரங்கள்"),
    "day": ("day", "days", "din", "दिन", "நாள்", "நாட்கள்"),
}
_UNIT_NAMES = {word: unit for unit, words in _DURATION_UNITS.items() for word in words}
_COUNTED_PERIOD = re.compile(r"(?<!\w)([\da-z\u0900-\u097f\u0b80-\u0bff]+) ("
                             + "|".join(sorted(_UNIT_NAMES, key=len, reverse=True)) + r")(?=$|[\s.,!?।])")
_GROUPED = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d+)?$")
_FILLERS = set("₹ rs inr rupee rupees rupaye rupay rupaiye रुपए रुपये it is was were actually only just exactly the thi tha hai hain ye yeh woh wo bas sirf कुल बस यह वह है थे थी था रुपए रुपे रूपये रुपये ரூபாய் ரூபாய்கள் மட்டும் தான் என் எனது ஆகும்".split())
_HI_CURRENCY = {"रुपये", "रुपए", "रुपे", "रूपये", "रुपया"}
_HI_BEFORE_AMOUNT = set(
    "मैंने हमने उसने उन्होंने मुझे हमें आय इनकम कमाई आमदनी आमदानी कमाया कमाए कमाये "
    "मिले मिला मिली वेतन तनख्वाह तनख़्वाह सैलरी मजदूरी मज़दूरी रकम राशि कुल सिर्फ सिर्फ़ "
    "केवल ठीक पूरे महीने माह साल सालाना हफ्ते दिन वर्ष बार अभी पहले बाद से में पर तक की "
    "के का को ने थी है हैं थे था यानी".split()
) | _HI_CURRENCY


def counted_period(text: str) -> tuple[str, str] | None:
    """Separate 'three months' from the rupee figure in the same utterance."""
    for match in _COUNTED_PERIOD.finditer(text):
        token, word = match.groups()
        try:
            count = int(token) if token.isdecimal() else _SMALL.get(tamil_number_text(token))
        except ValueError:
            continue
        if not isinstance(count, int) or count < 1:
            continue
        rest = text[:match.start()] + " " + text[match.end():]
        # In "my income is 5000 mahine ki", 5000 is the amount. A separate
        # duration either stands alone, is introduced by "for/last", or accompanies an amount.
        if (re.search(r"(?:income|salary|kamai|कमाई|इनकम|आय|வருமான)", rest)
                and not any(t[0].isdigit() or t in _SMALL or t in _SCALES for t in _TOKEN.findall(rest))
                and not re.search(r"(?:for|during|last|pichh?le|पिछले|கடந்த)\s+$", text[:match.start()])):
            continue
        unit = _UNIT_NAMES[word]
        duration = f"one {unit}" if count == 1 else f"{count} {unit}s"
        if re.search(r"(?:last|past|pichh?le|पिछले|கடந்த)\s+$", text[:match.start()]):
            duration = f"last {unit}" if count == 1 else f"last {duration}"
        return duration, rest
    return None


def is_money_answer(text: str) -> bool:
    """A number from an unrelated statement is not an answer to the income question."""
    text = tamil_number_text(normalize(text))
    if re.search(r"\b(?:bus|phone|house|flat|pin code|ticket|age|route|score|cost|price|spent|expense|fare)\b|किराया दिया|खर्च|बस नंबर|பேருந்து|செலவு|விலை|கட்டணம்", text):
        return False
    if re.search(
        r"\b(?:income|earn(?:ed|ings)?|received|salary|kamai|kamaye|kamaaye|kamaya|aay|rakam|"
        r"pichh?le? mahine|last month|annual|saalana|salana|yearly|paaye|mile)\b|आय|इनकम|आमदनी|आमदानी|कमाई|कमाए|कमाये|अर्जित|मिले|पिछले महीने|வருமானம்|சம்பாதி|தொகை|சம்பளம்|கிடைத்த|கடந்த மாதம்", text,
    ):
        return True
    return is_amount_phrase(text)


def is_amount_phrase(text: str) -> bool:
    """Does the normalized utterance consist entirely of a number and its currency/filler words?"""
    return all(token[0].isdigit() or token in _SMALL or token in _SCALES or token in _HUNDRED
               or token in _JOINS or token in _FILLERS or token in ".,।-"
               for token in _TOKEN.findall(text))


def _parse(tokens: list[str]) -> int | None:
    total = Decimal(0)
    chunk = Decimal(0)
    last_scale = float("inf")
    previous = None
    for token in tokens:
        if token in _JOINS:
            continue
        if token in _SCALES:
            scale = _SCALES[token]
            if not chunk or scale >= last_scale:
                return None
            total += chunk * scale
            chunk = Decimal(0)
            last_scale = scale
        elif token in _HUNDRED:
            if chunk <= 0 or chunk > 99 or previous in _HUNDRED:
                return None
            chunk *= 100
        else:
            if token[0].isdigit():
                if not _GROUPED.fullmatch(token):
                    return None
                value = Decimal(token.replace(",", ""))
            else:
                value = Decimal(str(_SMALL[token]))
            if previous and previous not in _SCALES and previous not in _HUNDRED:
                if previous not in _TENS or not 0 < value < 10:
                    return None
            chunk += value
        previous = token
    amount = total + chunk
    return int(amount) if amount == amount.to_integral_value() else None


def amount_in_rupees(text: str) -> int | None:
    text = tamil_number_text(normalize(text))
    text = re.sub(r"(?:\brs\.|रु\.)\s*", "rupees ", text)
    if measured := counted_period(text):
        _, text = measured
    # Hindi "do" means two; the English auxiliary in "I do tailoring" is not an amount.
    text = re.sub(r"\b(i|we|they|you) do\b", r"\1", text)
    if re.search(r"\b(?:saadhe|sadhe|sawa|sava|paune|paun|few|several)\b|साढ़े|सवा|पौने|சுமார்|தோராய|தெரியவில்லை", text):
        return None
    if re.search(r"[%$€£]|\b(?:paise|paisa|dollars?|usd|eur|euros?|gbp|pounds?|percent|percentage|billion|trillion|minus|negative|not|nahin|nahi|half|quarter)\b|पैसे|प्रतिशत|नहीं|ऋणात्मक|माइनस", text):
        return None
    for suffix in re.findall(r"\d([a-z]+)", text):
        if suffix not in _SCALES and suffix not in {"rs", "rupees", "inr"}:
            return None
    if re.search(r"(?<![\d])\.\d|\d[./]\d+[./]\d", text):
        return None
    if re.search(r"(?:minus|negative|माइनस|ऋणात्मक)|[-−]\s*(?:₹\s*)?\d|\d\s*[-–—]\s*\d", text):
        return None
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)
    # Ranges and alternatives represent uncertainty, even if only one bound is spoken.
    if re.search(r"\b(?:between|around|about|approximately|approx|lagbhag|maybe|shayad)\b|लगभग|शायद", text):
        return None
    groups: list[list[str]] = []
    group: list[str] = []
    for token in _TOKEN.findall(text):
        if token[0].isdigit() or token in _SMALL or token in _HUNDRED or token in _SCALES:
            group.append(token)
        elif token in _JOINS and group:
            group.append(token)
        elif group:
            groups.append(group)
            group = []
    if group:
        groups.append(group)
    numeral_tokens = _TOKEN.findall(text)
    if any(t in _HI_CURRENCY for t in numeral_tokens):
        first = next((i for i, t in enumerate(numeral_tokens)
                      if t[0].isdigit() or t in _SMALL or t in _HUNDRED or t in _SCALES), None)
        if (first and re.fullmatch(r"[\u0900-\u097f]+", numeral_tokens[first])
                and re.fullmatch(r"[\u0900-\u097f]+", numeral_tokens[first - 1])
                and numeral_tokens[first - 1] not in _HI_BEFORE_AMOUNT):
            # A currency after clear number words does not prove an earlier, unrecognised
            # multiplier was absent. A spoken numeral must begin at a known boundary.
            return None
    for i, token in enumerate(numeral_tokens):
        if token in _HI_CURRENCY | {"ரூபாய்", "ரூபாய்கள்"} and i:
            previous = numeral_tokens[i - 1]
            if not (previous[0].isdigit() or previous in _SMALL or previous in _HUNDRED or previous in _SCALES):
                # Digits can precede the currency (e.g. 18,750 रुपये) or follow it (रुपये 18750).
                # Do not discard unknown number words between a heard number and "rupees".
                if any(t[0].isdigit() or t in _SMALL for t in numeral_tokens[:i]):
                    return None
    if len(groups) != 1:
        return None
    return _parse(groups[0])
