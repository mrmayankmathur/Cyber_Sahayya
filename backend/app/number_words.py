"""Spoken whole-rupee amounts in the three dialogue languages."""

import re


HI_SMALL = "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे".split()
EN_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
EN_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
TA_SMALL = "பூஜ்ஜியம் ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது பத்து பதினொன்று பன்னிரண்டு பதின்மூன்று பதினான்கு பதினைந்து பதினாறு பதினேழு பதினெட்டு பத்தொன்பது".split()
TA_TENS = "பூஜ்ஜியம் பத்து இருபது முப்பது நாற்பது ஐம்பது அறுபது எழுபது எண்பது தொண்ணூறு".split()
TA_HUNDREDS = "பூஜ்ஜியம் நூறு இருநூறு முந்நூறு நானூறு ஐந்நூறு அறுநூறு எழுநூறு எண்ணூறு தொள்ளாயிரம்".split()


def _ta_link(word: str) -> str:
    """The combining ending used before a smaller number (எழுபது → எழுபத்து)."""
    if word.endswith("று"):
        return word[:-2] + "ற்று"
    if word.endswith("து"):
        return word[:-2] + "த்து"
    if word.endswith("ம்"):
        return word[:-2] + "த்து"
    return word


def _tamil(n: int) -> str:
    if n < 20:
        return TA_SMALL[n]
    if n < 100:
        tens, units = divmod(n, 10)
        word = TA_TENS[tens]
        return _ta_link(word) + " " + TA_SMALL[units] if units else word
    if n < 1_000:
        hundreds, rest = divmod(n, 100)
        word = TA_HUNDREDS[hundreds]
        return _ta_link(word) + " " + _tamil(rest) if rest else word
    if n < 100_000:
        thousands, rest = divmod(n, 1_000)
        # In the compound, the final short u in the preceding number joins long ā.
        word = "ஆயிரம்" if thousands == 1 else _tamil(thousands).removesuffix("ு") + "ாயிரம்"
        return _ta_link(word) + " " + _tamil(rest) if rest else word
    scale, unit = (10_000_000, "கோடி") if n >= 10_000_000 else (100_000, "லட்சம்")
    units, rest = divmod(n, scale)
    prefix = "ஒரு" if units == 1 else _tamil(units)
    combined = ("கோடியே" if scale == 10_000_000 else "லட்சத்து") if rest else unit
    return prefix + " " + combined + (" " + _tamil(rest) if rest else "")


def number_words(n: int, locale: str) -> str:
    if locale == "ta-IN":
        return _tamil(n)
    hindi = locale == "hi-IN"
    if hindi and n < 100:
        return HI_SMALL[n]
    if n < 20:
        return EN_SMALL[n]
    if n < 100:
        tens, rest = divmod(n, 10)
        return EN_TENS[tens] + (" " + EN_SMALL[rest] if rest else "")
    for size, hi, en in ((10_000_000, "करोड़", "crore"), (100_000, "लाख", "lakh"),
                         (1_000, "हज़ार", "thousand"), (100, "सौ", "hundred")):
        if n >= size:
            count, rest = divmod(n, size)
            words = number_words(count, locale) + " " + (hi if hindi else en)
            return words + (" " + number_words(rest, locale) if rest else "")
    raise ValueError("Expected a nonnegative whole number")


# Convert spoken Tamil compounds to the same number grammar used for Hindi/Hinglish.
# A token with an unknown suffix stays intact; substrings of unrelated words are not numbers.
_TA_TO_TOKENS = {word: EN_SMALL[n] for n, word in enumerate(TA_SMALL)}
_TA_TO_TOKENS.update({
    "சுழியம்": "zero", "பூஜ்யம்": "zero", "ஒரு": "one", "ஓர்": "one", "ரெண்டு": "two", "மூணு": "three",
    "நாலு": "four", "அஞ்சு": "five", "பதிமூன்று": "thirteen", "பதுனைந்து": "fifteen",
    "ஆயிரம்": "thousand", "ஆயிரத்து": "thousand", "ஆயிர": "thousand", "லட்சம்": "lakh",
    "லட்சத்து": "lakh", "இலட்சம்": "lakh", "இலட்சத்து": "lakh", "லட்ச": "lakh",
    "கோடி": "crore", "கோடியே": "crore", "மூவாயிரம்": "three thousand", "மூவாயிரத்து": "three thousand",
})
for n, word in enumerate(TA_TENS[2:], 2):
    _TA_TO_TOKENS[word] = EN_TENS[n]
    _TA_TO_TOKENS[_ta_link(word)] = EN_TENS[n]
    for unit, part in enumerate(TA_SMALL[1:10], 1):
        combined = _ta_link(word) + part
        value = EN_TENS[n] + " " + EN_SMALL[unit]
        _TA_TO_TOKENS[combined] = value
        # Joined written variants such as இருபத்தொன்று and முப்பத்தெட்டு.
        if part[0] in "ஒஇஆஐஏஎ":
            vowel = {"ஒ": "ொ", "இ": "ி", "ஆ": "ா", "ஐ": "ை", "ஏ": "ே", "எ": "ெ"}[part[0]]
            _TA_TO_TOKENS[_ta_link(word).removesuffix("ு") + vowel + part[1:]] = value
for n, word in enumerate(TA_HUNDREDS[1:], 1):
    _TA_TO_TOKENS[word] = EN_SMALL[n] + " hundred"
    _TA_TO_TOKENS[_ta_link(word)] = EN_SMALL[n] + " hundred"
for word, value in list(_TA_TO_TOKENS.items()):
    if not word.endswith("ு") or any(size in value for size in ("hundred", "thousand", "lakh", "crore")):
        continue
    stem = word[:-1]
    _TA_TO_TOKENS[stem + "ாயிரம்"] = value + " thousand"
    _TA_TO_TOKENS[stem + "ாயிரத்து"] = value + " thousand"


def tamil_number_text(text: str) -> str:
    """Translate only recognized Tamil number tokens, preserving all other speech."""
    def translate(match: re.Match) -> str:
        word = match.group()
        value = _TA_TO_TOKENS.get(word, word)
        if value == "thousand":
            # Tamil uses bare ஆயிரம் for one thousand. A preceding unrecognised
            # word could instead be a misheard multiplier; never supply one there.
            prefix = text[:match.start()].rstrip()
            if not prefix or prefix.endswith(("கடந்த மாதம்", "வருமானம்", "தொகை", "லட்சத்து", "கோடியே")):
                return "one thousand"
        return value

    return re.sub(r"[\u0b80-\u0bff]+", translate, text)
