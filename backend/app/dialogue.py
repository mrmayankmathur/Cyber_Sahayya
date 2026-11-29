"""Pure, question-scoped decisions for the Burari income-certificate conversation."""

import re
from dataclasses import dataclass
from typing import Any

from app.field_values import (
    AMOUNT, ANNUAL, CORRECTION, FAMILY, OWN_INCOME, correction_parts, field_value,
    frequency, from_proposal, named_field, period, personal_rate, requested_edit,
)
from app.indian_numbers import amount_in_rupees, is_amount_phrase, normalize
from app.registry import Workflow


@dataclass(frozen=True)
class Plan:
    fields: dict
    context: dict
    locale: str | None
    action: str
    text: str


_YES = {"yes", "yes please", "correct", "that's correct", "that's right", "right", "confirm",
        "haan", "han", "ha", "haan ji", "ji haan", "ji han", "sahi hai", "bilkul", "हाँ", "हां", "जी हाँ", "जी हां", "हां जी", "सही है", "हाँ सही है", "ஆம்", "ஆமாம்", "சரி", "சரிதான்"}
_NO = {"no", "nope", "incorrect", "wrong", "nahi", "nahin", "nhi", "ji nahi", "galat hai", "नहीं", "नही", "गलत है", "இல்லை", "தவறு"}
_REPEAT = {"repeat", "repeat please", "say that again", "please repeat", "phir bolo", "phir se bolo",
           "dobara bolo", "fir bolo", "फिर बोलो", "फिर से बोलो", "दोबारा बोलो", "फिर से बोलिए", "மீண்டும் சொல்லுங்கள்", "மறுபடியும் சொல்லுங்கள்"}
_EXPLAIN = {"explain", "explain please", "what does that mean", "samjhao", "samjha do", "iska matlab",
            "samjhaiye", "समझाओ", "समझाइए", "इसका मतलब", "ஆதாரம் என்ன", "விளக்குங்கள்", "விளக்கம்"}
_PAUSE = {"pause", "stop for now", "wait", "ruko", "ruk jao", "thahro", "रुको", "रुक जाओ", "இடைவேளை", "நிறுத்துங்கள்", "காத்திருங்கள்"}
_RESUME = {"resume", "continue", "go on", "jaari rakho", "jari rakho", "aage badho", "जारी रखो", "आगे बढ़ो", "தொடருங்கள்", "தொடரவும்"}
_REVIEW = {"review", "review please", "review karo", "show review", "show progress", "review my application",
           "show me my summary", "show my summary", "read the summary", "read my summary", "show me the summary",
           "show summary", "summary", "summary sunao", "saaransh", "saransh", "saaransh sunao", "saransh sunao",
           "saaransh bolo", "saransh bolo", "meri progress", "mera form dikhao", "सारांश", "सारांश सुनाओ",
           "सारांश सुनाइए", "मेरा सारांश सुनाइए", "समीक्षा", "रिव्यू", "பரிசீலனை", "சுருக்கம்", "சுருக்கம் காட்டுங்கள்"}
_APPROVE = {"approve", "i approve", "i approve the draft", "approve this draft", "approve my application",
            "main approve karti hoon", "main approve karta hoon", "main manzoori deti hoon", "manzoor hai",
            "मंजूर है", "मैं मंजूरी देती हूँ", "स्वीकृत करता हूँ", "अनुमोदित करता हूँ", "मंज़ूर है", "मैं मंज़ूरी देती हूँ", "ஒப்புக்கொள்கிறேன்", "ஒப்புதல் அளிக்கிறேன்", "இந்த விண்ணப்பத்தை ஏற்கிறேன்"}
_PROFILE = {"example profile use karo", "example profile chuno", "example profile select karo", "use example profile",
            "use the example profile", "select example profile", "choose example profile", "उदाहरण प्रोफ़ाइल चुनो", "மாதிரி விவரங்களைப் பயன்படுத்து", "மாதிரி சுயவிவரம்"}
_LOCALES = {
    "hi-IN": r"(?:hindi|हिंदी|हिन्दी|இந்தி|hi-in)",
    "en-IN": r"(?:english|angrezi|अंग्रेज़ी|अंग्रेजी|इंग्लिश|ஆங்கிலம்|en-in)",
    "ta-IN": r"(?:tamil|தமிழ்|तमिल|ta-in)",
}
_LANG_PROMPT = "हिंदी, English, தமிழ் — अपनी भाषा चुनें।"
_CONFIRM_LANGUAGE = {
    "hi-IN": "क्या हम हिंदी में बात करें? हाँ कहें या अपनी भाषा का नाम बोलें।",
    "ta-IN": "தமிழில் பேசலாமா? ஆம் என்று சொல்லுங்கள், அல்லது உங்கள் மொழியின் பெயரைச் சொல்லுங்கள்.",
    "en-IN": "Shall we continue in English? Say yes, or tell me which language you prefer.",
}
_CHOOSE_LANGUAGE = {
    "hi-IN": "हिंदी, तमिल या अंग्रेज़ी? अपनी भाषा का नाम बोलें या स्क्रीन पर चुनें।",
    "ta-IN": "தமிழ், இந்தி அல்லது ஆங்கிலம்? உங்கள் மொழியின் பெயரைச் சொல்லுங்கள் அல்லது திரையில் தேர்ந்தெடுங்கள்.",
    "en-IN": "Say Hindi, Tamil or English, or choose your language on screen.",
}


def _command(text: str) -> str:
    return " ".join(normalize(text).replace(",", " ").strip(" .!?।").split())


_QUESTION_WORDS = set((
    "kya kaun konsa kaunsa kahan kahaan kab kiske kiski kisko kaise kaisa kaisi kyun kyon kitna kitne kitni "
    "क्या कौन कहाँ कहां कब किस किसका किसकी किसके किससे किसको किसे कैसे कैसा कैसी क्यों क्यूँ कितना कितने कितनी "
    "என்ன ஏன் எது எந்த எப்போது எப்படி எங்கே எங்கு எத்தனை எவ்வளவு யார் யாரிடம்"
).split())


def _information_request(text: str) -> bool:
    # STT may omit punctuation. Interrogative grammar is independent of the rule corpus's vocabulary.
    clean = normalize(text)
    words = re.sub(r"[.,;:!?।？]", " ", clean).split()
    if "?" in clean or "？" in clean or _QUESTION_WORDS.intersection(words):
        return True
    if clean.startswith("do ") and is_amount_phrase(clean):
        # "Do lakh" is a Hindi amount. English questions such as "do I need proof" still follow below.
        return False
    if re.match(r"(?:who|what|when|where|why|which|how|is|are|was|were|do|does|did|can|could|would|should|must|may|will|if|agar|अगर|यदि)\s", clean):
        return True
    if re.search(r"\b(?:tell me|want to know|wondering|can i|do i|should i|must i|will i|would i)\b", clean):
        return True
    return any(word.endswith(("வேண்டுமா", "வேணுமா", "லாமா", "கிறதா", "ுமா", "தேவையா", "ணுமா")) for word in words)


def direct_request(text: str) -> str:
    """Keep an explicit request directed to the assistant actionable even when phrased politely."""
    if re.search(r"\b(?:if|whether|assuming|hypothetically)\b", text, re.IGNORECASE):
        return text
    body = re.sub(r"^(?:(?:could|can|would|will) you\s+)?(?:please\s+)?", "", text.strip(), flags=re.IGNORECASE)
    body = body.rstrip(" ?？.!।")
    if _command(body) in _REVIEW or re.match(r"^(?:change|correct|update|set|edit)\s+(?:my|the)\s+", body, re.IGNORECASE):
        return body
    if re.fullmatch(r"(?:क्या आप (?:मेरा )?सारांश सुना सकते हैं|kya aap (?:mera )?saaransh suna sakte (?:hain|hai))", _command(text)):
        return "review"
    return text


def yes_no(text: str) -> bool | None:
    command = _command(text)
    if command in _YES:
        return True
    if command in _NO:
        return False
    return None


def explicit_locale(text: str) -> str | None:
    """Match an entire language-selection command; code-switched words in a sentence do not pin a locale."""
    command = _command(text)
    tamil_requests = {"தமிழில் பேசுங்கள்": "ta-IN", "தமிழில் பேசவும்": "ta-IN", "இந்தியில் பேசுங்கள்": "hi-IN",
                      "ஆங்கிலத்தில் பேசுங்கள்": "en-IN"}
    if command in tamil_requests:
        return tamil_requests[command]
    prefix = (r"(?:(?:please|can you|can we|i want to|i would like to|i'd like to|मुझे|कृपया) )?"
              r"(?:(?:speak(?: to me)?(?: in)?|switch to|change (?:the )?language to|"
              r"talk(?: to me)? in|continue in|use|in) )?")
    directive = r"(?:baat (?:karo|kijiye)|bolo|boliye|बात (?:करो|करें|कीजिए|करनी है)|बोलो|बोलिए)"
    suffix = rf"(?: (?:please|instead)| (?:mein|me|में)(?: {directive})?| {directive})?"
    for locale, language in _LOCALES.items():
        if re.fullmatch(prefix + language + suffix, command):
            return locale
    return None


def recognition_locale(locale: str | None, context: dict) -> str | None:
    if locale:
        return locale
    candidate = context.get("detected_locale")
    if context.get("phase") == "CONFIRM_LANGUAGE" and candidate in {"hi-IN", "ta-IN"}:
        # A short Indic yes/no often needs a hint. An English guess can also be a
        # misidentified Hindi or Tamil utterance; leave that confirmation multilingual.
        return candidate
    return None


def language_turn(workflow: Workflow, fields: dict, context: dict, text: str, *,
                  recording: bool, detected: str | None) -> tuple[Plan, str]:
    phase = context.get("phase")
    candidate = context.get("detected_locale") if phase == "CONFIRM_LANGUAGE" else None
    selected = explicit_locale(text)
    if candidate in _CONFIRM_LANGUAGE and not selected:
        if yes_no(text) is True:
            selected = candidate
        else:
            # Speech recognizers may omit the comma in "No, Hindi please."
            # A bare "no Hindi" is ambiguous and should open the picker.
            reply = re.fullmatch(r"([^,\s]+)(,\s*|\s+)(.+)", text.strip())
            if reply:
                answer = yes_no(reply[1])
                request = _command(reply[3])
                alternative = explicit_locale(request)
                clear_choice = "," in reply[2] or " " in request
                if answer is True or (answer is False and clear_choice and alternative != candidate):
                    selected = alternative

    if selected and (not recording or phase in {"CONFIRM_LANGUAGE", "SELECT_LANGUAGE"}):
        plan = plan_turn(workflow, fields, context, None, selected)
        return plan, selected

    if recording and phase not in {"CONFIRM_LANGUAGE", "SELECT_LANGUAGE"}:
        # "Hindi" is a language request even when STT transcribes that word in
        # Latin script and reports English. Confirm the first spoken choice once.
        suggested = selected or detected
        if suggested in _CONFIRM_LANGUAGE:
            prompt = _CONFIRM_LANGUAGE[suggested]
            pending = {"phase": "CONFIRM_LANGUAGE", "detected_locale": suggested,
                       "previous_question": prompt, "awaiting_confirmation": "locale"}
            return Plan({}, pending, None, "confirm_language", prompt), suggested

    # An unclear or negative answer consumes the tentative guess. Subsequent speech
    # names a language, with automatic STT and the same three choices as the UI.
    reply_locale = detected if detected in _CHOOSE_LANGUAGE else candidate
    if reply_locale not in _CHOOSE_LANGUAGE:
        reply_locale = "hi-IN"
    prompt = _CHOOSE_LANGUAGE[reply_locale]
    pending = {"phase": "SELECT_LANGUAGE", "previous_question": prompt, "awaiting_confirmation": None}
    return Plan({}, pending, None, "choose_language", prompt), reply_locale


def localized(locale: str | None, hi: str, en: str, ta: str) -> str:
    return {"en-IN": en, "ta-IN": ta}.get(locale, hi)


def _wording(mapping, locale) -> str:
    return mapping[(locale or "hi-IN").split("-")[0]]


def display_value(value: Any, locale: str | None) -> str:
    if type(value) is int:
        digits = str(value)
        end = digits[-3:]
        groups = []
        for pos in range(len(digits) - 3, 0, -2):
            groups.insert(0, digits[max(0, pos - 2):pos])
        return "₹" + ",".join([*groups, end])
    if match := re.fullmatch(r"(last )?(\d+) (days|weeks|months|years)", str(value)):
        relative, count, unit = match.groups()
        hi, ta = {"days": ("दिन", "நாட்கள்"), "weeks": ("हफ़्ते", "வாரங்கள்"),
                  "months": ("महीने", "மாதங்கள்"), "years": ("साल", "ஆண்டுகள்")}[unit]
        return localized(locale, f"{'पिछले ' if relative else ''}{count} {hi}", str(value),
                         f"{'கடந்த ' if relative else ''}{count} {ta}")
    translations = {
        "income_certificate": ("आय प्रमाण पत्र", "income certificate", "வருமானச் சான்றிதழ்"),
        "delhi.north.burari": ("बुराड़ी, उत्तरी दिल्ली", "Burari, North Delhi", "புராரி, வடக்கு டெல்லி"),
        "last month": ("पिछला महीना", "last month", "கடந்த மாதம்"),
        "this month": ("यह महीना", "this month", "இந்த மாதம்"),
        "last week": ("पिछला हफ़्ता", "last week", "கடந்த வாரம்"),
        "last year": ("पिछला साल", "last year", "கடந்த ஆண்டு"),
        "this year": ("यह साल", "this year", "இந்த ஆண்டு"),
        "self": ("आवेदक स्वयं", "the applicant", "விண்ணப்பதாரர்"),
        "one day": ("एक दिन", "one day", "ஒரு நாள்"), "one week": ("एक हफ़्ता", "one week", "ஒரு வாரம்"),
        "one month": ("एक महीना", "one month", "ஒரு மாதம்"), "one year": ("एक साल", "one year", "ஒரு ஆண்டு"),
        "monthly": ("हर महीने", "monthly", "மாதந்தோறும்"), "weekly": ("हर हफ़्ते", "weekly", "வாரந்தோறும்"),
        "daily": ("हर दिन", "daily", "தினமும்"), "yearly": ("हर साल", "yearly", "ஆண்டுதோறும்"),
        "one-time": ("सिर्फ़ एक बार", "once", "ஒரே ஒரு முறை"), "irregular": ("अनियमित", "irregular", "எப்போதாவது"),
        "AVAILABLE": ("उपलब्ध है", "available", "உள்ளது"),
        "UNKNOWN": ("उपलब्धता पता नहीं", "availability unknown", "தெரியவில்லை"),
        "UNAVAILABLE": ("उपलब्ध नहीं है", "unavailable", "இல்லை"),
    }
    return localized(locale, *translations[value]) if value in translations else str(value)


def _required(workflow, fields):
    return next((name for name, spec in workflow.demo_fields.items()
                 if spec.required and not fields.get(name, {}).get("confirmed")), None)


def _question(workflow, fields, locale, field=None, *, read_value=True) -> dict:
    if field == "jurisdiction" and not fields.get("service", {}).get("confirmed"):
        field = "service"
    field = field or _required(workflow, fields)
    if field is None:
        return {"phase": "AWAIT_REVIEW", "field": None, "awaiting_confirmation": None,
                "previous_question": localized(locale, "सभी ज़रूरी जानकारियों की पुष्टि हो गई है। क्या आप सारांश सुनना चाहते हैं?",
                                                "The demo fields are confirmed. Would you like to review the summary?", "எல்லா விவரங்களும் உறுதிசெய்யப்பட்டன. சுருக்கத்தைக் கேட்க விரும்புகிறீர்களா?")}
    spec = workflow.demo_fields[field]
    proposed = fields.get(field)
    waiting = None
    text = _wording(spec.question, locale)
    if read_value and proposed and spec.role != "routing":
        label = _wording(spec.label, locale)
        value = display_value(proposed["value"], locale)
        text = localized(locale, f"{label} — {value}। क्या यह सही है?",
                          f"I recorded {value} for {label}. Is that correct?", f"{label} — {value}. இது சரியா?")
        waiting = field
    return {"phase": "COLLECT", "field": field, "awaiting_confirmation": waiting, "previous_question": text}


def _result(action, patch, ctx, locale, prefix=""):
    return Plan(patch, ctx, locale, action, " ".join(part for part in (prefix, ctx["previous_question"]) if part))


def refreshed_intake_context(workflow, fields, context, locale):
    """Replace a saved yes/no prompt from older clients with the open discovery question."""
    waiting = context.get("awaiting_confirmation")
    if (context.get("phase") == "COLLECT" and waiting in {"service", "jurisdiction"}
            and not fields.get(waiting, {}).get("confirmed")):
        return _question(workflow, fields, locale, read_value=False)
    return None


def _new_record(workflow, field, value, *, confirmed=False) -> dict:
    return {"type": workflow.fields[field], "value": value, "confirmed": confirmed}


def _edit(workflow, fields, field, locale):
    previous = fields.get(field)
    patch = {field: {**previous, "confirmed": False}} if previous and previous["confirmed"] else {}
    ctx = _question(workflow, fields, locale, field, read_value=False)
    return _result("request_edit", patch, ctx, locale)


def _discover_route(workflow: Workflow, fields: dict, text: str) -> dict:
    """Resolve a stated service and residential area without treating a keyword mention as consent."""
    service_selected = fields.get("service", {}).get("confirmed")
    area_selected = fields.get("jurisdiction", {}).get("confirmed")
    if service_selected and area_selected:
        return {}
    clean = normalize(text).strip(" .!?।")
    if re.search(r"\b(?:not|never|don't|or|ya|nahi[n]?|nhi|nahin|maybe)\b|(?:^|[\s,])(?:नहीं|नही|या|शायद|இல்லை|அல்லது)(?:$|[\s,])", clean):
        return {}
    if re.match(r"(?:do|does|did|is|was|what|which|where|how|why|kya|क्या|कैसे|कहाँ)(?:\s|$)", clean):
        return {}
    service_aliases = "|".join(re.escape(normalize(s)) for s in workflow.intake_aliases.service)
    area_aliases = "|".join(re.escape(normalize(s)) for s in workflow.intake_aliases.jurisdiction)
    # Match whole expressions, including Indic combining marks which regex \b splits.
    service_pattern = rf"(?<![^\s,])(?:{service_aliases})(?=$|[\s,.!?।])"
    area = rf"(?:{area_aliases})(?=$|[\s,.!?।]|யில்|யிலிருந்து)"
    division = r"(?:north delhi|delhi|दिल्ली|उत्तर दिल्ली|उत्तरी दिल्ली|தில்லி|டெல்லி|வடக்கு டெல்லி)"
    bare_area = rf"(?:{division}[\s,]+)?{area}(?:[\s,]+{division})?"
    named_together = re.fullmatch(rf"{service_pattern}(?:\s*,\s*|\s+(?:for|in)\s+){bare_area}", clean)
    service = re.search(service_pattern, clean)
    patch = {}
    if service and not service_selected:
        before, after = clean[:service.start()].strip(), clean[service.end():].strip()
        request_before = re.search(r"(?:\b(?:need|want|get|apply for|prepare|make|seeking|help with)(?: an?| my| the)?|(?:मुझे|हमें|mujhe|humein))$", before)
        request_after = re.match(r"(?:ban[aw]+n[ai]|banwa do|chahiye|ke liye apply|बन[व]?ाना|बनवा दो|चाहिए|का आवेदन|के लिए आवेदन|வேண்டும்|தேவை|விண்ணப்பிக்க|please|for my|for a scholarship)(?:$|[\s,.!?।])", after)
        other_certificate = re.search(r"\bcertificate\b|pram[a]+n patr|प्रमाण\s*पत्र|சான்றிதழ்", before + " " + after)
        if not other_certificate and ((not before and not after) or request_before or request_after or named_together):
            patch["service"] = _new_record(workflow, "service", workflow.service_id, confirmed=True)

    if not (patch or service_selected) or area_selected or not workflow.demo_fields["jurisdiction"].required:
        return patch
    residence = rf"\b(?:i(?:'m| am) from|i live in|i reside in|my locality is|i stay in)\s+{bare_area}(?=$|\s+and\b|[,.;!?]\s*(?:$|i\b|and\b|mujhe\b|मुझे))"
    hindi = rf"{area}\s+(?:mein|me|में|से|se)\s+(?:(?:reht[ai]|raht[ai]|रहत[ाी])\s+)?(?:hu[n]?|hoo[n]?|हूँ|हूं)(?=$|[\s,.!?।])"
    tamil = rf"{area}(?:யில்|யிலிருந்து| இல்)\s*(?:வசிக்கிறேன்|இருக்கிறேன்|வருகிறேன்|வந்தேன்)"
    if named_together or re.fullmatch(bare_area, clean) or any(re.search(pattern, clean) for pattern in (residence, hindi, tamil)):
        patch["jurisdiction"] = _new_record(workflow, "jurisdiction", workflow.jurisdiction_id, confirmed=True)
    return patch


def _withdrawn_route(workflow, fields, text):
    clean = normalize(text).strip(" .!?।")
    old, replacement = correction_parts(text)
    for key in ("jurisdiction", "service"):
        if not fields.get(key, {}).get("confirmed"):
            continue
        aliases = [normalize(name) for name in getattr(workflow.intake_aliases, key)]
        if replacement and normalize(old).strip(" .,।") in aliases:
            return key
        name = "(?:" + "|".join(map(re.escape, aliases)) + ")"
        negative = r"(?:nahi[n]?|nhi|नहीं|नही)(?=$|[\s,.।])"
        if key == "jurisdiction":
            patterns = (
                rf"\bi (?:do not|don't|no longer) (?:live|reside|stay) in {name}(?=$|[\s,.])",
                rf"^i (?:live in|reside in|stay in|am from) .+?[,]?\s+not (?:in |from )?{name}$",
                rf"^(?:(?:main|mai|mein|मैं|हम|hum)\s+)?{name}\s+(?:mein|me|se|में|से)\s+{negative}",
            )
        else:
            patterns = (
                rf"^(?:mujhe|humein|मुझे|हमें)\s+{name}\s+{negative}",
                rf"\bi (?:do not|don't|no longer) (?:need|want) (?:an? |the )?{name}(?=$|[\s,.])",
                rf"^i (?:need|want|am applying for) .+?[,]?\s+not (?:an? |the )?{name}$",
            )
        if any(re.search(pattern, clean) for pattern in patterns):
            return key
    return None


def _profile(workflow, fields, locale):
    patch = {}
    sections = []
    for field, value in workflow.example_profile.values.items():
        if field not in fields:
            patch[field] = {**_new_record(workflow, field, value), "origin": "example_profile"}
            spec = workflow.demo_fields[field]
            number = re.match(r"\d+\.", spec.section)
            sections.append(f"{number.group()} {_wording(spec.label, locale)}" if number else spec.section)
    prefix = localized(locale, "उदाहरण प्रोफ़ाइल से भरे गए भाग", "Sections filled from the example profile", "மாதிரி விவரங்களிலிருந்து நிரப்பிய பகுதிகள்")
    note = f"{prefix} — {', '.join(dict.fromkeys(sections))}." if sections else localized(
        locale, "यह विवरण पहले से दर्ज है।", "These details are already recorded.", "இந்த விவரங்கள் ஏற்கெனவே பதிவாகியுள்ளன.",
    )
    return _result("example_profile_selected", patch, _question(workflow, fields | patch, locale), locale, note)


def _replacement_target(old_text: str, fields: dict) -> str | None:
    old_text = old_text.strip(" .,।")
    if not old_text:
        return None
    text_matches = [name for name, record in fields.items() if isinstance(record["value"], str)
                    and normalize(record["value"]) == normalize(old_text)]
    if len(text_matches) == 1:
        return text_matches[0]
    old_value = amount_in_rupees(old_text)
    if old_value is None:
        return None
    exact = [key for key in (AMOUNT, ANNUAL) if fields.get(key, {}).get("value") == old_value]
    if exact:
        return exact[0] if len(exact) == 1 else None
    # Spoken corrections commonly elide "hazaar": "pandrah nahi, baarah hazaar".
    matches = [key for key in (AMOUNT, ANNUAL)
               if fields.get(key, {}).get("value") in (old_value * 1_000, old_value * 100_000)]
    return matches[0] if len(matches) == 1 else None


def _values(workflow, fields, context, original, proposal):
    normalized = normalize(original)
    waiting = context.get("awaiting_confirmation")
    current = context.get("field") or waiting or _required(workflow, fields)
    if current not in workflow.demo_fields:
        current = _required(workflow, fields)
    old, replacement = correction_parts(original)
    named = named_field(normalized)
    target = named or _replacement_target(old, fields) or current
    span = period(replacement)
    cadence = frequency(replacement)
    own = re.search(OWN_INCOME, normalized) is not None
    household = re.search(FAMILY, normalized) is not None
    if current in {"income_period", "income_frequency"} and AMOUNT in fields and not named:
        if re.search(CORRECTION, normalized) and field_value(AMOUNT, replacement) is not None:
            target = AMOUNT
    # A generic "income is 2 lakh" can answer the pending household question.
    # An explicitly personal income entry always belongs to its own period.
    if current == ANNUAL and named == AMOUNT and not own and not old:
        target = ANNUAL
    if target is None:
        return {}, None
    short_period = span in {"one month", "one week", "one day", "last month", "this month", "last week"}
    if (target == ANNUAL and (own or short_period or cadence in {"monthly", "weekly", "daily"})
            or target == AMOUNT and household):
        return {}, None
    # "Proof nahi hai" reports a document status; its negation is part of the answer.
    answer = original if target == "document_availability" else replacement
    value = field_value(target, answer)
    if old and target in {"address", "applicant_name"} and value and target in fields:
        previous = str(fields[target]["value"])
        old_span = field_value(target, old)
        if isinstance(old_span, str) and len(re.findall(re.escape(old_span), previous, re.I)) == 1:
            value = re.sub(re.escape(old_span), lambda _: value, previous, count=1, flags=re.I)
    direct = value is not None
    if not direct and target == current and proposal is not None:
        value = from_proposal(proposal, current, answer)
    if value is None:
        return {}, target
    values = {target: value}
    if target == AMOUNT:
        if own:
            values["income_owner"] = "self"
        if source := field_value("occupation", replacement):
            values["occupation"] = source
        # A bare four-digit rupee amount is not a calendar year.
        if span and not span.isdigit():
            values["income_period"] = span
        if own and not cadence:
            cadence = personal_rate(normalize(replacement), span)
    if target in {AMOUNT, "income_period", "income_frequency"} and cadence:
        values["income_frequency"] = cadence
        span_for_rate = {"monthly": "one month", "yearly": "one year", "weekly": "one week", "daily": "one day"}
        if cadence in span_for_rate and "income_period" not in values and (target == AMOUNT or "income_period" not in fields):
            values["income_period"] = span_for_rate[cadence]
    patch = {field: _new_record(workflow, field, val, confirmed=direct) for field, val in values.items()}
    return patch, target


def _after_answer(workflow, fields, patch, target, locale):
    """Acknowledge a stated answer and ask for missing information in the same turn."""
    updated = fields | patch
    if not patch[target]["confirmed"]:
        return _result("field_proposed", patch, _question(workflow, updated, locale, target), locale)
    next_field = None
    if target in {AMOUNT, "income_period", "income_frequency"} and AMOUNT in updated:
        next_field = next((key for key in ("income_period", "income_frequency")
                           if not updated.get(key, {}).get("confirmed")), None)
    ctx = _question(workflow, updated, locale, next_field)
    if target in {AMOUNT, ANNUAL, "applicant_name"}:
        value = display_value(patch[target]["value"], locale)
        if target == AMOUNT and "income_frequency" in patch:
            rate = display_value(patch["income_frequency"]["value"], locale)
            value = f"{value} {rate}"
        ack = localized(locale, f"ठीक है, {value}।", f"Got it, {value}.", f"சரி, {value}.")
        ctx["previous_question"] = f"{ack} {ctx['previous_question']}"
    corrected = target in fields and fields[target]["value"] != patch[target]["value"]
    return _result("corrected" if corrected else "field_recorded", patch, ctx, locale)


def plan_turn(workflow: Workflow, fields: dict, context: dict, locale: str | None,
              text: str, proposal: object | None = None) -> Plan:
    """A turn proposes field patches; the caller binds decisions to a locked, current session."""
    text = direct_request(text)
    command = _command(text)
    if selected := explicit_locale(command):
        field = context.get("field") or context.get("awaiting_confirmation")
        if field not in workflow.demo_fields:
            field = None
        ctx = _question(workflow, fields, selected, field,
                        read_value=field is None or context.get("awaiting_confirmation") == field)
        if context.get("phase") == "PAUSED":
            ctx = {**ctx, "resume_phase": ctx["phase"], "phase": "PAUSED"}
        return _result("language_selected", {}, ctx, selected)
    if not locale:
        return Plan({}, context, None, "choose_language", _LANG_PROMPT)

    phase = context.get("phase")
    if normalized_context := refreshed_intake_context(workflow, fields, context, locale):
        context = normalized_context
    question = context.get("previous_question") or _question(workflow, fields, locale)["previous_question"]
    waiting = context.get("awaiting_confirmation")
    current = context.get("field") or (waiting if waiting in workflow.demo_fields else None) or _required(workflow, fields)
    if command in _REPEAT:
        return Plan({}, context, locale, "repeat", question)
    if phase == "COMPLETED" and command in _APPROVE | _YES:
        return Plan({}, context, locale, "already_generated", question)
    if command in _EXPLAIN:
        explanation = (_wording(workflow.demo_fields[current].explanation, locale)
                       if current in workflow.demo_fields else
                       localized(locale, "मंज़ूरी देने से पहले सारांश में दर्ज जानकारी जाँच लें।",
                                  "Check the entries in this summary before approving the draft.", "ஒப்புதல் அளிப்பதற்கு முன் இந்தச் சுருக்கத்திலுள்ள விவரங்களைச் சரிபாருங்கள்."))
        return Plan({}, context, locale, "explain", f"{explanation} {question}")
    if command in _PAUSE:
        ctx = {**context, "phase": "PAUSED", "resume_phase": context.get("resume_phase", phase)}
        return Plan({}, ctx, locale, "pause", localized(locale, "ठीक है। आगे बढ़ने के लिए ‘जारी रखो’ कहें।",
                                                        "Paused. Say 'continue' when you are ready.", "இடைநிறுத்தப்பட்டது. தயாரானதும் ‘தொடருங்கள்’ என்று சொல்லுங்கள்."))
    if phase == "PAUSED":
        if command not in _RESUME:
            return Plan({}, context, locale, "paused", localized(locale, "आगे बढ़ने के लिए ‘जारी रखो’ कहें।",
                                                                   "Say 'continue' to resume.", "மீண்டும் தொடங்க ‘தொடருங்கள்’ என்று சொல்லுங்கள்."))
        ctx = dict(context)
        ctx["phase"] = ctx.pop("resume_phase", "COLLECT")
        return Plan({}, ctx, locale, "resume", question)
    if command in _RESUME or (phase == "PARTIAL_REVIEW" and command in _YES):
        return _result("resume", {}, _question(workflow, fields, locale), locale)
    if command in _REVIEW or (phase == "AWAIT_REVIEW" and command in _YES):
        return Plan({}, context, locale, "review", question)
    if _information_request(text):
        message = localized(locale, "इस सवाल का जवाब मैं अभी पक्का नहीं बता सकता।",
                            "I don't have a verified answer to that question.",
                            "இந்தக் கேள்விக்கு உறுதியான பதில் இப்போது என்னிடம் இல்லை.")
        return Plan({}, context, locale, "unanswered_question", f"{message} {question}")
    if command in _APPROVE or (phase == "REVIEW" and waiting == "final_approval" and command in _YES):
        if phase == "REVIEW" and waiting == "final_approval":
            return Plan({}, context, locale, "approve", localized(locale, "आपने मसौदे को मंज़ूरी दी।", "You approved the draft.", "நீங்கள் வரைவுக்கு ஒப்புதல் அளித்துள்ளீர்கள்."))
        return Plan({}, context, locale, "approval_unavailable", localized(
            locale, "पहले सभी ज़रूरी जानकारियों की पुष्टि करें और आख़िरी सारांश देखें।",
            "Confirm the required entries and review the final summary before approving.", "முதலில் தேவையான விவரங்களை உறுதிசெய்து இறுதிச் சுருக்கத்தைச் சரிபாருங்கள்.",
        ))
    if command in _PROFILE and fields.get("service", {}).get("confirmed") and fields.get("jurisdiction", {}).get("confirmed"):
        return _profile(workflow, fields, locale)
    if edit := requested_edit(command):
        return _edit(workflow, fields, edit, locale)

    if command in _YES | _NO:
        if phase == "REVIEW" and command in _NO:
            ctx = {"phase": "COLLECT", "field": None, "awaiting_confirmation": None,
                   "previous_question": localized(locale, "कौन सी जानकारी बदलनी है?", "Which entry would you like to change?", "எந்த விவரத்தை மாற்ற விரும்புகிறீர்கள்?")}
            return _result("request_edit", {}, ctx, locale)
        if current == "document_availability" and not waiting:
            value = "AVAILABLE" if command in _YES else "UNAVAILABLE"
            patch = {current: _new_record(workflow, current, value, confirmed=True)}
            return _after_answer(workflow, fields, patch, current, locale)
        if phase == "collecting_income" and waiting in workflow.demo_fields:
            # v1 seeds asked an either/or question about the period. Read back the amount explicitly.
            return _result("clarify", {}, _question(workflow, fields, locale, waiting), locale)
        if waiting in workflow.demo_fields:
            if command in _NO:
                return _edit(workflow, fields, waiting, locale)
            if waiting == "applicant_name" and "candidate_name" in context:
                record = _new_record(workflow, waiting, context["candidate_name"], confirmed=True)
            elif waiting in fields:
                record = {**fields[waiting], "confirmed": True}
            else:
                return Plan({}, context, locale, "clarify", question)
            patch = {waiting: record}
            return _result("field_confirmed", patch, _question(workflow, fields | patch, locale), locale)
        return Plan({}, context, locale, "clarify_intake" if current in {"service", "jurisdiction"} else "clarify", question)

    if revoked := _withdrawn_route(workflow, fields, text):
        return _edit(workflow, fields, revoked, locale)
    if route := _discover_route(workflow, fields, text):
        return _result("field_recorded", route, _question(workflow, fields | route, locale), locale)
    patch, target = _values(workflow, fields, context, text, proposal)
    # Before a service is named, keep volunteered income but don't map an ambiguous goal to a form field.
    if current == "service" and target not in {AMOUNT, ANNUAL}:
        patch = {}
    if not patch:
        if current in {"service", "jurisdiction"}:
            if current == "service":
                hint = localized(locale, "इस डेमो में आय प्रमाण पत्र का मसौदा तैयार हो सकता है।",
                                 "This demo can prepare an income certificate draft.", "இந்த மாதிரியில் வருமானச் சான்றிதழ் வரைவைத் தயாரிக்கலாம்.")
            else:
                hint = localized(locale, "इस डेमो में बुराड़ी का आवेदन उपलब्ध है।",
                                 "This demo currently covers Burari.", "இந்த மாதிரி இப்போது புராரி பகுதிக்கு உள்ளது.")
            return _result("clarify_intake", {}, _question(workflow, fields, locale, current), locale, hint)
        # Speech transcripts often lowercase names. Ask before assigning an ambiguous short
        # phrase to a citizen's identity; a mistaken or unrelated phrase never edits the form.
        if (current == "applicant_name" and not waiting and re.fullmatch(r"[a-z]+(?: [a-z]+){0,3}", text)
                and field_value("applicant_name", f"Mera naam {text} hai") == text):
            ctx = _question(workflow, fields, locale, current, read_value=False)
            ctx.update(awaiting_confirmation=current, candidate_name=text, previous_question=localized(
                locale, f"क्या आवेदन पर आपका नाम {text} लिखें?", f"Should I enter {text} as your name?", f"உங்கள் பெயரை {text} என்று எழுதலாமா?",
            ))
            return _result("clarify", {}, ctx, locale)
        return Plan({}, context, locale, "clarify", question)
    return _after_answer(workflow, fields, patch, target, locale)
