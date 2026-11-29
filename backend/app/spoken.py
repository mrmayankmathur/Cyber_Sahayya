"""Prepare a TTS utterance without altering any citizen field or the displayed reply."""

from functools import lru_cache
import re
import shutil
import subprocess
import unicodedata

from app.number_words import number_words


# Standard spellings for common Hinglish terms and the fictional example. Other user
# words are transliterated for the Hindi voice only; the original remains in the form.
_HI_WORDS = {
    "asha": "आशा", "udaharan": "उदाहरण", "kumari": "कुमारी", "kumar": "कुमार",
    "gali": "गली", "burari": "बुराड़ी", "delhi": "दिल्ली", "silai": "सिलाई", "silaai": "सिलाई",
    "scholarship": "स्कॉलरशिप", "house": "हाउस", "meri": "मेरी",
    "mera": "मेरा", "apni": "अपनी", "apna": "अपना", "hai": "है", "hain": "हैं", "kamai": "कमाई",
    "khud": "खुद", "ki": "की", "ke": "के", "liye": "लिए", "beti": "बेटी", "sirf": "सिर्फ़",
    "pichhle": "पिछले", "mahine": "महीने", "thi": "थी", "ya": "या", "har": "हर", "lagbhag": "लगभग",
    "itni": "इतनी", "hoti": "होती", "family": "फ़ैमिली", "income": "इनकम", "english": "अंग्रेज़ी",
    "last": "लास्ट", "month": "मंथ", "monthly": "मंथली", "certificate": "सर्टिफ़िकेट",
    "hindi": "हिंदी", "tamil": "तमिल", "se": "से", "main": "मैं", "taiyaar": "तैयार",
}
_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", "ए बी सी डी ई एफ़ जी एच आई जे के एल एम एन ओ पी क्यू आर एस टी यू वी डब्ल्यू एक्स वाई ज़ेड".split()))
_AMOUNT_OR_NUMBER = re.compile(r"(₹\s*)?(\d+(?:,\d+)*)(?!\d)")


@lru_cache(maxsize=1)
def _transliterator() -> str | None:
    return shutil.which("uconv")


def _native_hindi(text: str) -> str:
    text = re.sub(r"[A-Za-z]+", lambda m: _HI_WORDS.get(m.group().lower(), m.group()), text)
    if not re.search(r"[A-Za-z]", text):
        return text
    executable = _transliterator()
    if executable:
        try:
            # ICU's Unicode transliterator leaves existing Devanagari unchanged.
            result = subprocess.run([executable, "-x", "Latin-Devanagari"], input=text, text=True,
                                    capture_output=True, timeout=2, check=True)
            text = result.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    # If ICU is unavailable, spell any remaining Latin letters audibly.
    return re.sub(r"[A-Za-z]+", lambda m: " ".join(_LETTERS[c.lower()] for c in m.group()), text)


def tts_text(display_text: str, locale: str | None) -> str:
    """Amounts stay in digits in the UI and are spoken in the reply language."""
    language = locale or "en-IN"
    currency = {"hi-IN": "रुपये", "en-IN": "rupees", "ta-IN": "ரூபாய்"}.get(language, "rupees")

    def spell(match):
        digits = "".join(str(unicodedata.decimal(c)) for c in match.group(2) if c.isdecimal())
        if digits == "1" and match.group(1):
            return {"hi-IN": "एक रुपया", "ta-IN": "ஒரு ரூபாய்"}.get(language, "one rupee")
        # IDs and strings of leading zeroes must retain each constituent digit.
        if (len(digits) > 1 and digits.startswith("0")) or len(digits) > 18:
            word = " ".join(number_words(int(c), language) for c in digits)
        else:
            word = number_words(int(digits), language)
        return word + (" " + currency if match.group(1) else "")

    text = _AMOUNT_OR_NUMBER.sub(spell, display_text)
    return _native_hindi(text) if language == "hi-IN" else text
