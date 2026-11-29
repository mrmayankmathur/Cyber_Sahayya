"""Ground proposed Burari demo values in the current question and the citizen's words."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.indian_numbers import amount_in_rupees, counted_period, is_money_answer, normalize


AMOUNT = "last_month_income_inr"
ANNUAL = "annual_family_income_inr"

ANNUAL_TERMS = r"\b(?:annual|annually|saalana|salana|salaana|yearly|per year|a year|for the (?:full )?year|saal bhar|saal ki)\b|सालाना|वार्षिक|साल (?:भर की|की)|ஆண்டு|வருட|வருஷ"
AMOUNT_TERMS = r"\b(?:income|salary|amount|rakam|kamaye|kamaaye|kamaya|kamai|aay|earn|earned|earnings|maasik|masik|last month|pichh?le? mahine)\b|इनकम|आमदनी|आमदानी|आय|कमाए|कमाये|रकम|कमाई|पिछले महीने|சம்பாதி|வருமானம்|தொகை|கடந்த மாதம்"
FAMILY = r"\b(?:family|household|parivaar|parivar|ghar ki)\b|परिवार|घर की|குடும்ப"
OWN_INCOME = r"\b(?:my (?:(?:own|monthly|weekly|annual) )?(?:income|salary|earnings)|i earn(?:ed)?|meri (?:khud ki |apni )?(?:income|salary|kamai|aay))\b|मेरी (?:खुद की |अपनी )?(?:इनकम|कमाई|आमदनी|आमदानी|आय|सैलरी)|मैंने.{0,55}(?:कमाए|कमाये|कमाया)|(?:எனது|என்|என்னுடைய) வருமானம்"
CORRECTION = r"(?:\b(?:correct|change|update|correction|actually|instead|badlo|badal|sudhar|sudhaaro|sudharo|galat|nahi|nahin)\b|नहीं|गलत|बदलो|सुधार|இல்லை|அல்ல|திருத்து|மாற்று)"
_NEGATED = re.compile(r"(?:\b(?:nahi|nahin|nhi)\b|नहीं|नही|இல்லை|அல்ல)\s*[,;।]?\s*", re.IGNORECASE)
_NOISE = re.compile(
    r"\b(?:joke|jokes|weather|score|cricket|football|recipe|pizza|poem|song|movie|temperature|"
    r"mausam|mazak|chutkula|suno|batao|sunao|hello|ignore|instructions?|password|token|"
    r"bitcoin|capital of|who is|what is|how to|what's|calculate|tell me)\b|"
    r"मौसम|चुटकुल|क्रिकेट|समाचार|बताओ|सुनाओ|कविता|வானிலை|கிரிக்கெட்|செய்தி|விளையாட்டு",
)
_LABELS = {
    "applicant_name": r"(?:\b(?:my name|applicant name|mera naam|mera nam|naam|name (?:is|to))\b|मेरा नाम|नाम बदल|என் பெயர்|எனது பெயர்)",
    "address": r"(?:\b(?:my address|address (?:is|to)|mera pata|ghar ka pata|gali|street|lane)\b|मेरा पता|गली|முகவரி|தெரு)",
    "purpose": r"(?:\b(?:purpose|scholarship|pension ke liye|admission ke liye|uddeshya|maksad)\b|उद्देश्य|छात्रवृत्ति|स्कॉलरशिप|உதவித்தொகை|உதவித் தொகை|நோக்கம்)",
    "income_owner": r"(?:\b(?:income (?:owner|earner)|whose income|my own income|meri khud ki|kamai kiski)\b|मेरी खुद की|आय किसकी|என்னுடைய வருமானம்|எனது வருமானம்|என் வருமானம்)",
    "occupation": r"(?:\b(?:occupation|income source|source of income|aay ka srot|kamai ka zariya|silai|silaai|tailoring)\b|सिलाई|आय का स्रोत|தையல்|வேலையிலிருந்து)",
    "income_frequency": r"(?:\b(?:frequency|how often|kitni baar|har mahine|every month|once a week)\b|हर महीने|कितनी बार|ஒவ்வொரு மாதமும்|மாதந்தோறும்)",
    "income_period": r"(?:\b(?:income period|kis avadhi|kis period)\b|किस अवधि|எந்த காலம்)",
    "document_availability": r"(?:\b(?:income proof|document|documents|aay ka pramaan|salary slip)\b|दस्तावेज़|दस्तावेज|आय का प्रमाण|வருமான ஆதாரம்|வருமானத்திற்கான ஆதாரம்)",
}
_PREFIX = {
    "applicant_name": r"(?:mera (?:poora )?(?:naam|nam)|my (?:full )?name(?: is|'s)|the name is|मेरा नाम|என் பெயர்|எனது பெயர்)\s*",
    "address": r"(?:my (?:present )?address is|i live (?:at|in)|mera (?:ghar ka )?pata|मेरा पता|என் முகவரி|எனது முகவரி)\s*",
    "purpose": r"(?:the purpose is|my purpose is|purpose is|mera maksad|मेरा मकसद|விண்ணப்பத்தின் நோக்கம்)\s*",
    "income_owner": r"(?:the income (?:is|belongs to)|income owner is|income earner is|kamai kiski|आय किसकी|வருமானம் ஈட்டியவர்)\s*",
    "occupation": r"(?:i (?:earn (?:from|by)|work (?:as|in)|am (?:a|an))|my income (?:is )?from|source of income is|income source is|mera (?:kaam|kamai ka zariya)|मैं काम करती हूँ|मेरा काम|என் தொழில்|எனது தொழில்)\s*",
}
_FIELD_COMMAND = {
    "applicant_name": r"name|naam|नाम", "address": r"(?:present )?address|pata|पता",
    "purpose": r"purpose|maksad|उद्देश्य", "occupation": r"income source|occupation|kaam|काम",
    "income_owner": r"income owner|income earner", "income_period": r"income period|period",
    "income_frequency": r"frequency", "document_availability": r"document availability",
}
_OCCUPATIONS = r"\b(?:silai|silaai|tailor(?:ing)?|sewing|tuition|teaching|tutor|farming|agriculture|wages|salary|rent|pension|shopkeeper|shopkeeping|business|carpentry|driver|mazdoori|majdoori|kheti|kiraya|naukri|dukaan|dukan|freelance|freelancing)\b|सिलाई|मजदूरी|मज़दूरी|खेती|वेतन|किराया|पेंशन|தையல்|கூலி|வாடகை|சம்பளம்|விவசாயம்|ஓய்வூதியம்"
_OWNER = r"\b(?:me|mine|myself|self|mother|father|daughter|son|husband|wife|brother|sister|spouse|meri|meri khud ki|meri apni|meri maa|mere pita|pati|patni|khud ki|parivaar|parivar)\b|मेरी|मेरा|मेरे|स्वयं|पति|पत्नी|माता|पिता|என்னுடைய|என் சொந்த|எனது|தாய்|தந்தை|அம்மா|அப்பா|கணவர்|மனைவி|மகன்|மகள்"


def _choice(text: str, patterns: dict[str, str]) -> str | None:
    choices = [value for value, pattern in patterns.items() if re.search(pattern, text)]
    return choices[0] if len(choices) == 1 else None


def period(text: str) -> str | None:
    text = normalize(text)
    if measured := counted_period(text):
        return measured[0]
    value = _choice(text, {
        "last month": r"last month|previous month|pichh?le? mahine|pichhle maheene|पिछले महीने|पिछला महीना|पिछले माह|கடந்த மாதம்|சென்ற மாதம்",
        "this month": r"this month|is mahine|इस महीने|இந்த மாதம்",
        "last week": r"last week|pichh?le? hafte|पिछले हफ्ते|கடந்த வாரம்",
        "last year": r"last year|pichh?le? saal|पिछले साल|पिछले वर्ष|கடந்த ஆண்டு|சென்ற ஆண்டு",
        "this year": r"this year|is saal|इस साल|இந்த ஆண்டு",
    })
    if value:
        return value
    duration = _choice(text, {
        "one month": r"\b(?:monthly|per month|a month|one month|for the month|mahine ki|mahine ka|maheene ki|maheene ka|mahina|maasik|masik)\b|^month$|एक महीना|एक माह|महीने (?:की|का)|प्रति माह|मासिक|ஒரு மாதம்|மாதத்திற்கு|மாதாந்திர",
        "one year": r"\b(?:annually|annual|yearly|per year|a year|one year|saalana|salana|saal ki|saal ka|saal bhar|ek saal)\b|^year$|एक साल|एक वर्ष|साल (?:की|का|भर)|सालाना|वार्षिक|ஒரு ஆண்டு|ஒரு வருடம்|வருடத்திற்கு|ஆண்டிற்கு|ஆண்டுக்கு",
        "one week": r"\b(?:weekly|per week|a week|one week|hafte ki|hafte ka)\b|^week$|एक हफ़्ता|हफ़्ते की|हफ्ते की|साप्ताहिक|ஒரு வாரம்|வாரத்திற்கு",
        "one day": r"\b(?:daily|per day|a day|one day|din ki|din ka)\b|^day$|एक दिन|दिन की|दैनिक|ஒரு நாள்|தினசரி",
    })
    reference = re.fullmatch(
        r"(?:for |during |fy |fy-)?(?:\d{4}(?:[-/–]\d{2,4})?|"
        r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
        r"(?: \d{4})?|\d+ (?:months?|weeks?|days?|mahine|महीने))", text.strip(" .।"),
    )
    return reference.group() if reference else duration


def frequency(text: str) -> str | None:
    if re.search(r"not every|not monthly|har mahine nah[iy]|हर महीने नहीं|மாதந்தோறும் இல்லை", normalize(text)):
        return None
    return _choice(normalize(text), {
        "monthly": r"\b(?:monthly|every month|per month|once a month|har mahine|har maheene|maasik|masik)\b|हर महीने|प्रति माह|मासिक|மாதத்திற்கு|ஒவ்வொரு மாதமும்|மாதந்தோறும்|மாதம் ஒரு முறை",
        "weekly": r"\b(?:weekly|every week|once a week|har hafte)\b|हर हफ्ते|साप्ताहिक|வாரந்தோறும்|ஒவ்வொரு வாரமும்",
        "daily": r"\b(?:daily|every day|har din|roz)\b|हर दिन|रोज़|रोज|தினமும்|நாள்தோறும்",
        "yearly": r"\b(?:yearly|annually|every year|per year|once a year|har saal|saalana|salana)\b|हर साल|सालाना|ஆண்டுதோறும்|வருடந்தோறும்",
        "one-time": r"\b(?:one[- ]time|just once|once only|only once|sirf ek baar|ek hi baar|ek baar)\b|^once$|एक ही बार|सिर्फ एक बार|ஒரே ஒரு முறை|ஒரு முறை மட்டும்",
        "irregular": r"\b(?:irregular(?:ly)?|kabhi kabhi|kabhi-kabhi|not regular|varies|no fixed frequency)\b|कभी कभी|कभी-कभी|अनियमित|எப்போதாவது|அவ்வப்போது",
    })


def personal_rate(text: str, span: str | None) -> str | None:
    """Distinguish 'my income is a lakh a month' from earnings for one particular month."""
    if span not in {"one month", "one year"}:
        return None
    if re.search(r"\b(?:for|over|during|in) (?:a|one) (?:month|year)\b|"
                 r"\b(?:ek|1) (?:mahin|maheen|saal)|(?:एक|1) (?:महीने|साल)", text):
        return None
    if re.search(r"\b(?:a (?:month|year)|(?:mahine|maheene|saal) (?:ki|ka))\b|(?:महीने|साल) (?:की|का)", text):
        return "monthly" if span == "one month" else "yearly"
    return None


def availability(text: str) -> str | None:
    text = normalize(text).strip(" .।")
    # Reporting one specific document says nothing conclusive about all family-income proof.
    if re.search(r"salary slip|salary certificate|tax return|वेतन पर्ची|सैलरी स्लिप|சம்பளச் சீட்டு|சம்பள சீட்டு", text):
        return None
    if re.search(r"\b(?:electricity|bus|stock|job|ticket|water|internet)\b|बिजली|पानी", text):
        return None
    if re.search(r"not sure|don.t know|do not know|unknown|pata na?h[iy]|malum nahi|मालूम नहीं|पता नहीं|नहीं पता|தெரியவில்லை|தெரியாது", text):
        return "UNKNOWN"
    if re.search(r"unavailable|not available|don.t have|do not have|nahi hai|nahin hai|नहीं है|இல்லை|கிடைக்கவில்லை", text):
        return "UNAVAILABLE"
    if re.search(r"\bavailable\b|\bi have (?:it|the|a|income)|mere paas hai|मेरे पास है|உள்ளது|இருக்கிறது|கிடைக்கிறது", text):
        return "AVAILABLE"
    return None


def _clean(field: str, original: str) -> tuple[str, bool]:
    text = original.strip().strip(" .!।")
    pattern = _PREFIX.get(field)
    explicit = False
    if pattern and (match := re.match(pattern, text, re.I)):
        text = text[match.end():]
        explicit = True
    if field in _FIELD_COMMAND:
        command = rf"(?:please )?(?:change|correct|update|set) (?:my |the )?(?:{_FIELD_COMMAND[field]}) (?:to|as)\s+"
        if match := re.match(command, text, re.I):
            text = text[match.end():]
            explicit = True
    text = re.sub(r"\s+(?:hai|hain|है|हैं)$", "", text.strip(), flags=re.I).strip(" .,।")
    return text, explicit


def field_value(field: str, original: str) -> str | int | None:
    text = normalize(original)
    if not text or _NOISE.search(text) or re.search(r"[?？]", text):
        return None
    if field != "document_availability" and re.search(
        r"\b(?:unknown|unsure|no idea|pata nahi|pata nahin|not sure|don.t know|do not know)\b|पता नहीं|नहीं पता|தெரியவில்லை|தெரியாது", text,
    ):
        return None
    if field in {AMOUNT, ANNUAL}:
        return amount_in_rupees(text) if is_money_answer(text) else None
    if field == "income_period":
        return period(text)
    if field == "income_frequency":
        return frequency(text)
    if field == "document_availability":
        return availability(text)
    value, explicit = _clean(field, original)
    if not value:
        return None
    if field == "applicant_name":
        words = value.split()
        if not 1 <= len(words) <= 7 or any(c.isdigit() for c in value) or not all(
            re.fullmatch(r"[a-zA-Z\u0900-\u097f\u0b80-\u0bff]+(?:[-'’][a-zA-Z\u0900-\u097f\u0b80-\u0bff]+)*", word) for word in words
        ):
            return None
        if re.search(
            r"\b(i|it|the|is|are|can|will|kya|hai|please|my|don.t|want|like|main|mujhe|aaj|kaun|kahan|not|nahi|nahin)\b"
            r"|क्या|मुझे|मैं|आज|कौन|कहाँ|कैसे|नहीं|ஏன்|யார்|என்ன செய்வது|தெரியவில்லை|இல்லை", normalize(value),
        ):
            return None
        if explicit or all(word[0].isupper() for word in words) or re.search(r"[\u0900-\u097f\u0b80-\u0bff]", value):
            return value
    if field == "address" and (explicit or re.search(
        r"\b(?:gali|galli|street|lane|road|house|village|ward|colony|nagar|block|mohalla|burari|delhi|flat|sector)\b|गली|बुराड़ी|दिल्ली|नगर|मकान|पता|தெரு|சாலை|வீடு|புராரி|டெல்லி", text,
    )):
        return value
    if field == "purpose" and (explicit or re.search(
        r"\b(?:for|scholarship|admission|pension|fees|education|school|benefit|certificate|ke liye|ke lie)\b|छात्रवृत्ति|के लिए|स्कूल|दाखिल|உதவித்தொகை|உதவித் தொகை|கல்வி|என்பதற்காக|வேண்டும்", text,
    )):
        return value
    if field == "income_owner":
        if explicit or re.search(_OWNER, text) or re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)+", value):
            return value
    if field == "occupation":
        if explicit:
            return value
        if match := re.search(_OCCUPATIONS, original, re.I):
            return match.group()
    return None


def correction_parts(text: str) -> tuple[str, str]:
    """Split a spoken replacement, keeping the old words available for disambiguation."""
    split = _NEGATED.split(text, maxsplit=1)
    if len(split) == 2 and split[1].strip(" .!?"):
        return split[0], split[1]
    if match := re.search(r"\b(?:from|not)\s+(.+?)\s*(?:\bto\b|\bbut\b|,\s+(?:it was|it is|i meant)\b)\s*(.+)", text, re.I):
        return match.group(1), match.group(2)
    if match := re.match(r"not (.+?)[,;]\s+(.+)", text, re.I):
        return match.group(1), match.group(2)
    if match := re.fullmatch(r"(.+?)[,;]?\s+not\s+(.+)", text, re.I):
        replacement, old = match.groups()
        if amount_in_rupees(replacement) is not None and amount_in_rupees(old) is not None:
            return old, replacement
    return "", text


def named_field(text: str) -> str | None:
    if re.search(_LABELS["document_availability"], text):
        return "document_availability"
    if re.search(ANNUAL_TERMS, text) and re.search(FAMILY, text):
        return ANNUAL
    if re.search(AMOUNT_TERMS, text) and amount_in_rupees(correction_parts(text)[1]) is not None:
        return AMOUNT
    for field, pattern in _LABELS.items():
        if re.search(pattern, text):
            return field
    return None


_EDIT_LABELS = {
    "service": "service|seva|सेवा", "jurisdiction": "jurisdiction|subdivision|kshetra|क्षेत्र",
    "applicant_name": "name|applicant name|naam|नाम", "address": "address|present address|pata|पता",
    "purpose": "purpose|maksad|उद्देश्य", "income_owner": "income owner|earner|kamaane waale",
    "occupation": "income source|occupation|kamai ka zariya|kaam", AMOUNT: "amount|rakam|income amount|रकम",
    "income_period": "income period|kamai ki avadhi|period", "income_frequency": "frequency|income frequency",
    ANNUAL: "annual (?:family )?income|saalana (?:family )?(?:income|aay)|saalana parivaar ki aay",
    "document_availability": "document availability|income proof|document|documents",
}


def requested_edit(text: str) -> str | None:
    for field, label in _EDIT_LABELS.items():
        if re.fullmatch(rf"(?:(?:please |i (?:want|need) to )?(?:change|edit|correct|update) (?:my |the )?(?:{label})|"
                        rf"(?:mera |meri )?(?:{label})(?: ko)? (?:badlo|sudharo|badalna hai|बदलो|बदलना है))", text):
            return field
    return None


class FieldProposal(BaseModel):
    """An optional model may suggest one grounded value for the question currently asked."""
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["propose_field"]
    field: str
    value: str | int
    evidence: str


def from_proposal(proposal: object, field: str | None, original: str) -> str | int | None:
    try:
        suggestion = FieldProposal.model_validate(proposal)
    except ValidationError:
        return None
    if suggestion.intent != "propose_field" or field != suggestion.field or not suggestion.evidence.strip():
        return None
    text = normalize(original)
    evidence = normalize(suggestion.evidence)
    if not re.search(r"(?<!\w)" + re.escape(evidence) + r"(?!\w)", text):
        return None
    if _NOISE.search(text) or "?" in text or re.search(
        r"\b(?:don.t know|do not know|unknown|unsure|isn.t|not|nahi|nahin)\b|पता नहीं|नहीं|தெரியவில்லை|இல்லை", text,
    ):
        return None
    if field in {"service", "jurisdiction"}:
        return None
    if field in {AMOUNT, ANNUAL}:
        # A model's evidence span can omit a misheard multiplier in the same amount.
        # Apply numeric and uncertainty checks to the citizen's complete answer.
        amount = field_value(field, original)
        return amount if amount is not None and amount == suggestion.value else None
    parsed = field_value(field, suggestion.evidence)
    if parsed is not None:
        if parsed == suggestion.value or (isinstance(parsed, str) and normalize(parsed) == normalize(str(suggestion.value))):
            return parsed
        return None
    # Free-form descriptions can be grounded in the speaker's own explicit framing.
    if field in _PREFIX and re.search(_PREFIX[field], text):
        if isinstance(suggestion.value, str) and normalize(suggestion.value) == evidence:
            return suggestion.evidence.strip()
    return None
