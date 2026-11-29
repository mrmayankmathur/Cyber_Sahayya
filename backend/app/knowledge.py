"""Scope-filtered BM25 lookup of reviewed public passages. All data is loaded locally."""

import math
import unicodedata
from collections import Counter
from datetime import date, datetime
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.indian_numbers import normalize
from app.registry import FIXTURE_DIR


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    service: str
    scope: str
    source_title: str
    source_url: str
    section: str
    checked_on: date
    publication_date: date | None = None
    effective_date: date | None = None
    valid_until: date | None = None
    source_type: Literal["order", "guideline", "service_page", "form", "jurisdiction"]
    review_status: Literal["reviewed", "pending", "withdrawn"]
    excerpt: str
    review_note: str | None = None
    review_method: str | None = None
    applicability: str | None = None

    @field_validator("source_url")
    @classmethod
    def public_source(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("An excerpt needs its HTTPS source URL")
        return value


class Passage(Citation):
    topic: str
    position: str
    answer: dict[str, str]
    keywords: tuple[str, ...] = ()
    proof_items: tuple[str, ...] = ()
    when_answering_attestation: dict[str, str] | None = None

    @field_validator("answer", "when_answering_attestation")
    @classmethod
    def localized_answers(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is not None and not all(value.get(lang, "").strip() for lang in ("hi", "en", "ta")):
            raise ValueError("Supply the reviewed answer in each supported language")
        return value

    def citation(self) -> Citation:
        return Citation.model_validate(self.model_dump(include=set(Citation.model_fields)))


class Corpus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    excerpts: tuple[Passage, ...]

    @model_validator(mode="after")
    def unique_ids(self):
        if len({p.id for p in self.excerpts}) != len(self.excerpts):
            raise ValueError("Duplicate official excerpt ID")
        return self


class RuleAnswer(BaseModel):
    status: Literal["supported", "unverified", "unresolved", "needs_context"]
    text: str
    citations: tuple[Citation, ...] = ()
    corpus_version: str


@lru_cache(maxsize=1)
def load_corpus() -> Corpus:
    with (FIXTURE_DIR / "official_excerpts.v1.yaml").open(encoding="utf-8") as stream:
        return Corpus.model_validate(yaml.safe_load(stream))


def _words(text: str) -> list[str]:
    # Combining vowel marks are part of Hindi and Tamil words. Python's \w splits them.
    return "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in normalize(text)).split()


# Both questions and documents use the same vocabulary. Compound terms are matched first.
_ALIASES = {
    "payslip": "salary slip|salary slips|payslip|payslips|pay slip|pay slips|wage slip|tankhwa ki parchi|tankhwah ki parchi|tankhwa ki slip|tankhwah ki slip|salary ki slip|वेतन पर्ची|सैलरी स्लिप|सैलरी स्लिप्स|तनख्वाह की पर्ची|तनख्वाह की स्लिप|சம்பளச் சீட்டு|சம்பள சீட்டு",
    "salary": "salary|tankhwa|tankhwah|tankha|तनख्वाह|तनख़्वाह|वेतन|சம்பளம்",
    "proof": "proof|proofs|prove|proving|evidence|pramaan|praman|saboot|सबूत|प्रमाण|प्रूफ|ஆதாரம்|ஆதாரமாக|சான்று",
    "income": "income|aay|aamdani|kamai|आय|कमाई|आमदनी|इनकम|வருமானம்|வருமான",
    "family": "family|household|parivar|parivaar|परिवार|पारिवारिक|குடும்ப|குடும்பத்தின்",
    "document": "document|documents|dastavez|कागज|कागज़|दस्तावेज|दस्तावेज़|ஆவணம்|ஆவணங்கள்",
    "attest": "attest|attestation|attested|self attestation|self attest|self attested|gazetted officer|gazetted|attesting|अटेस्ट|अटेस्टेशन|सत्यापित|सत्यापन|स्वप्रमाणित|स्वप्रमाणन|சுய சான்றொப்பம்|சான்றொப்பம்|சான்றளிக்க",
    "officer": "officer|afsar|adhikari|अफसर|अधिकारी|ऑफिसर|அதிகாரி|அதிகாரியிடம்",
    "signature": "signature|signatures|sign|signing|hastakshar|dastakhat|दस्तखत|दस्तख़त|हस्ताक्षर|கையொப்பம்|கையொப்பமிட",
    "original": "original|originals|asli|mool|physical verification|मूल|असली|ओरिजिनल|அசல்|நேரில் சரிபார்ப்பு",
    "district": "district|jurisdiction|subdivision|sub division|sdm|zila|jila|ज़िला|जिला|उपखंड|एसडीएम|மாவட்டம்",
    "address": "address|location|locality|pata|पता|पते|इलाका|முகவரி|முகவரியை",
    "deadline": "deadline|timeline|kitne din|kitne dino mein|kab milega|how long|how many days|कितने दिन|कितने दिनों में|कब मिलेगा|எத்தனை நாட்கள்|எத்தனை நாட்களில்",
    "annual": "annual|yearly|saalana|salana|सालाना|वार्षिक|ஆண்டு",
    "income_certificate": "income certificate|income certificates|aay praman patra|aay pramaan patra|आय प्रमाण पत्र|आय प्रमाणपत्र|வருமான சான்றிதழ்|வருமானச் சான்றிதழ்",
    "obc_certificate": "obc certificate|obc certificates|obc|ओबीसी प्रमाण पत्र|ओबीसी प्रमाणपत्र|ओबीसी|ஓபிசி சான்றிதழ்",
    "delhi": "delhi|dilli|दिल्ली|தில்லி|டெல்லி",
    "burari": "burari|buradi|बुराड़ी|बुरारी|புராரி",
    "certificate": "certificate|certificates|प्रमाण पत्र|प्रमाणपत्र|praman patra|pramaan patra|சான்றிதழ்",
}
_PHRASES = {tuple(_words(alias)): token for token, aliases in _ALIASES.items() for alias in aliases.split("|")}
_LONGEST = max(map(len, _PHRASES))


def _tokens(text: str) -> list[str]:
    words = _words(text)
    result = []
    index = 0
    while index < len(words):
        for size in range(min(_LONGEST, len(words) - index), 0, -1):
            token = _PHRASES.get(tuple(words[index:index + size]))
            if token:
                result.append(token)
                index += size
                break
        else:
            result.append(words[index])
            index += 1
    return result


_QUESTIONS = set(_words("kya kaun konsa kaunsa kaise kyun kyon kahan किस क्या कौन कैसे क्यों कहाँ "
                       "which what why who where how must should required जरूरी ज़रूरी "
                       "வேண்டுமா என்ன எது எப்படி யார் எங்கே தேவையா ஏன்"))
_QUESTION_OPENERS = set("is are do does will can may need could would".split())
_NEGATIVE = set(_words("no missing nahi nahin nhi नहीं नही बिना without இல்லை கிடையாது"))
_ACCEPTANCE = set(_words("alternative substitute instead accepted accept acceptable chalega chalegi chalta valid enough kaafi "
                        "मान्य चलेगा चलेगी विकल्प स्वीकार बदले जगह काफी काफ़ी மாற்றாக ஏற்கப்படுமா போதுமா"))
# Check whether a particular substitute is being proposed, even if the query also names a payslip.
_SUBSTITUTE = set(_words("whatsapp व्हाट्सएप व्हाट्सऐप व्हाट्सएप्प வாட்ஸ்அப் message sms screenshot invoice "
                        "चिट्ठी मैसेज संदेश बैंक स्टेटमेंट रसीद हलफनामा மெசேஜ் செய்தி bank statement itr form16 "
                        "receipt letter affidavit email note agreement"))
_PROOF_TOPICS = {"income_proof", "salary_slip"}
_ORIGINAL_TOPICS = {"originals", "physical_verification", "original_declaration"}
_OTHER_RULES = set(_words("stamp stamps notary notarised notarized stampaper fee fees charges eligibility eligible "
                          "शुल्क स्टाम्प मुहर फीस पात्रता शुल्क shulk muhar fees கட்டணம் முத்திரை தகுதி"))


def _question_kind(text: str, tokens: set[str]) -> str | None:
    ordered = _words(text)
    words = set(ordered)
    named_document = bool(words & _SUBSTITUTE or ("16" in words and words & {"form", "फॉर्म", "फ़ॉर्म", "படிவம்"}))
    question = "?" in normalize(text) or bool(words & _QUESTIONS) or bool(ordered and ordered[0] in _QUESTION_OPENERS)
    seeking_alternative = (bool(words & _ACCEPTANCE) or ("as" in words and "proof" in tokens)
                           or (question and bool(words & {"use", "submit", "work", "count", "देना", "लगाना", "kaam", "काम"})))
    if ("attest" in tokens or {"officer", "signature"} <= tokens) and (question or "officer" in tokens or len(tokens) == 1):
        return "attestation"
    if "original" in tokens and (question or len(tokens) == 1):
        return "originals"
    if question and (tokens & (_OTHER_RULES | {"signature"})):
        return "unverified_rule"
    if question and tokens & {"proof", "document"} and tokens & {
        "address", "identity", "id", "residence", "residency", "school", "age", "पहचान", "निवास", "उम्र", "முகவரி", "அடையாள",
    }:
        return "unverified_rule"
    if "payslip" in tokens and (seeking_alternative or question or words & _NEGATIVE):
        # A proposed substitute needs direct evidence of acceptance; a generic mention of proof cannot establish it.
        if seeking_alternative or (question and named_document):
            return "alternative"
        return "proof"
    if seeking_alternative and (tokens & {"proof", "document"} or named_document or (question and words & _ACCEPTANCE)):
        return "alternative"
    if question and named_document:
        return "alternative"
    if "deadline" in tokens:
        return "deadline"
    if question and "address" in tokens and tokens.isdisjoint({"proof", "document"}):
        return "present_address"
    if question and ("district" in tokens or {"burari", "delhi"} <= tokens):
        return "jurisdiction"
    if question and "family" in tokens and "annual" in tokens and "proof" not in tokens:
        return "form_fields"
    if question and (tokens & {"proof", "document"} or ("salary" in tokens and words & _NEGATIVE)):
        # Asking about a named piece of evidence is more specific than the general requirement.
        return "proof" if tokens & {"income", "family", "salary"} else "unverified_rule"
    return None


def applicable_passages(corpus: Corpus, service: str, jurisdiction: str, as_of: date) -> list[Passage]:
    return [
        p for p in corpus.excerpts
        if p.review_status == "reviewed" and p.service in (service, "*")
        and (p.scope in ("*", jurisdiction) or jurisdiction.startswith(p.scope + "."))
        and (not p.effective_date or p.effective_date <= as_of)
        and (not p.publication_date or p.publication_date <= as_of)
        and (not p.valid_until or as_of <= p.valid_until)
    ]


def rank_bm25(query: str, passages: list[Passage]) -> list[Passage]:
    """Okapi BM25 with document frequencies computed only in the eligible corpus."""
    if not passages:
        return []
    documents = [Counter(_tokens(" ".join([p.excerpt, *p.keywords, *p.proof_items, *p.answer.values()]))) for p in passages]
    average_length = sum(doc.total() for doc in documents) / len(documents)
    if not average_length:
        return []
    scores = [0.0] * len(documents)
    for word in dict.fromkeys(_tokens(query)):
        count = sum(word in doc for doc in documents)
        if not count:
            continue
        idf = math.log1p((len(documents) - count + 0.5) / (count + 0.5))
        for i, doc in enumerate(documents):
            tf = doc[word]
            length_factor = 1.2 * (0.25 + 0.75 * doc.total() / average_length)
            scores[i] += idf * tf * 2.2 / (tf + length_factor)
    return [p for score, p in sorted(zip(scores, passages), key=lambda pair: (-pair[0], pair[1].id)) if score > 0]


def _resolve(passages: list[Passage]) -> tuple[Passage | None, list[Passage]]:
    """Resolve competing *positions* on one issue, retaining opposing citations if ambiguous."""
    if len({p.position for p in passages}) == 1:
        return passages[0], []
    orders = [p for p in passages if p.source_type == "order"]
    if orders:
        # A more specific order controls when at least as recent. A later broad order
        # versus an earlier local exception needs a reviewed determination of applicability.
        for candidate in orders:
            start_date = candidate.effective_date
            if start_date is None:
                continue
            if all(
                other.position == candidate.position or (
                    other.effective_date is not None
                    and (other.service == "*" or candidate.service == other.service)
                    and (other.scope in ("*", candidate.scope) or candidate.scope.startswith(other.scope + "."))
                    and start_date >= other.effective_date
                    and (start_date > other.effective_date
                         or candidate.scope != other.scope or candidate.service != other.service)
                ) for other in orders
            ):
                # Later lower-authority guidance may indicate that the order was replaced.
                newer_guidance = any(p.position != candidate.position and p.source_type != "order"
                                     and (p.effective_date or date.min) > start_date
                                     for p in passages)
                if not newer_guidance:
                    return candidate, []
    competing = {}
    for p in passages:
        competing.setdefault(p.position, p)
    return None, list(competing.values())


def _local(lang: str, hi: str, en: str, ta: str) -> str:
    return {"en": en, "ta": ta}.get(lang, hi)


_PROOF_QUESTION_WORDS = set(_tokens(
    "can could would may will is are do does i we my our the a an copy of as for be considered use submit accepted "
    "valid work instead acceptable count proof document income family substitute for in my application "
    "income certificate obc certificate delhi burari kya mera mere meri ki ka ke chalega "
    "chalegi hai hoga kya kya क्या मेरी मेरे मेरा की का के से है चलेगी चलेगा मान्य स्वीकार प्रमाण "
    "என் எனது இந்த ஆவணம் சான்று ஏற்கப்படுமா போதுமா"
))
_PLACE_QUESTION_WORDS = set(_tokens(
    "which what where is in under the a of to my me am i do does this area live fall belong comes an administrative revenue district address "
    "kis kaun se mein me hai ka kya ke meri mera padta aata kiski ke kis ज़िले जिले ज़िले किस कौन से में का है "
    "कौनसा पड़ता आता मेरा मेरी क्या कहाँ எது எந்த எங்கே income certificate"
))


def _listed_proof(text: str, passage: Passage) -> bool:
    # A listed payslip cannot make an unlisted message *about* that payslip admissible.
    words = _tokens(text)
    for item in passage.proof_items:
        name = _tokens(item)
        for start in range(len(words) - len(name) + 1):
            if words[start:start + len(name)] == name:
                rest = words[:start] + words[start + len(name):]
                if set(rest) <= _PROOF_QUESTION_WORDS:
                    return True
    return False


def _covers_place(text: str, passage: Passage) -> bool:
    named_words = set(_tokens(text)) - _PLACE_QUESTION_WORDS
    reviewed = " ".join((passage.excerpt, *passage.keywords, *passage.answer.values()))
    return named_words <= set(_tokens(reviewed))


_SERVICE_MODIFIERS = {"the", "this", "my", "our", "a", "an", "mere", "is", "इस", "मेरे", "delhi", "burari"}
_KNOWN_PLACES = {"burari", "delhi", "north", "uttar", "उत्तर", "उत्तरी", "வடக்கு"}
_NON_PLACES = set(_tokens("the this my our your a an person place office application form document original income "
                         "family total case general cash writing english hindi tamil advance online income certificate "
                         "घर कागज फॉर्म आवेदन आय परिवार कुल मामले दस्तावेज income proof counter"))


def _question_scope(tokens: list[str], service: str | None, jurisdiction: str | None) -> tuple[str | None, str | None]:
    """A place/service in a question can narrow reading scope without routing the application."""
    named_services = {token for token in tokens if token in {"income_certificate", "obc_certificate"}}
    if len(named_services) > 1 or (service and named_services and service not in named_services):
        return None, jurisdiction
    for i, token in enumerate(tokens):
        if token == "certificate" and i and tokens[i - 1] not in _SERVICE_MODIFIERS:
            return None, jurisdiction
    if named_services:
        service = next(iter(named_services))
    # Unknown explicit locatives must not inherit the session's place.
    for i, token in enumerate(tokens):
        if (token == "in" or (token == "from" and i and tokens[i - 1] in {"apply", "applying", "am"})) and i + 1 < len(tokens):
            if tokens[i + 1] not in _NON_PLACES | _KNOWN_PLACES:
                return service, None
        if token in {"mein", "में"} and i and tokens[i - 1] not in _NON_PLACES | _KNOWN_PLACES:
            return service, None
    if "burari" in tokens:
        return service, "delhi.north.burari"
    if "delhi" in tokens:
        return service, "delhi"
    return service, jurisdiction


def answer_rule_question(text: str, *, service: str | None, jurisdiction: str | None, locale: str | None,
                         corpus: Corpus | None = None, as_of: date | None = None) -> RuleAnswer | None:
    """Return a read-only rule answer, or None so the workflow can handle an ordinary answer."""
    tokens = _tokens(text)
    kind = _question_kind(text, set(tokens))
    if kind is None:
        return None
    corpus = corpus or load_corpus()
    lang = (locale or "hi-IN").split("-")[0]
    if lang not in {"hi", "en", "ta"}:
        lang = "hi"

    def reply(status, message: str, sources=()):
        return RuleAnswer(status=status, text=message, corpus_version=corpus.version,
                          citations=tuple(p.citation() for p in sources))

    service, jurisdiction = _question_scope(tokens, service, jurisdiction)
    if not service:
        return reply("needs_context", _local(lang, "आप किस सेवा के नियम पूछ रहे हैं?",
                                             "Which service are you asking about?", "எந்தச் சேவை பற்றி கேட்கிறீர்கள்?"))
    if not jurisdiction:
        return reply("needs_context", _local(lang, "आप किस जगह के लिए यह नियम पूछ रहे हैं?",
                                             "Which area is the application for?", "விண்ணப்பம் எந்தப் பகுதிக்கானது?"))

    eligible = applicable_passages(corpus, service, jurisdiction, as_of or datetime.now(ZoneInfo("Asia/Kolkata")).date())
    ranked = rank_bm25(text, eligible)
    topics = {"proof": _PROOF_TOPICS, "alternative": _PROOF_TOPICS, "originals": _ORIGINAL_TOPICS,
              "attestation": {"attestation"}, "jurisdiction": {"jurisdiction"}, "form_fields": {"form_fields"},
              "deadline": {"processing_time"}, "present_address": {"present_address"}, "unverified_rule": set()}[kind]
    if kind == "deadline":
        # A time printed on a form is insufficient evidence for the current processing time.
        eligible = [p for p in eligible if p.source_type != "form"]
    if kind == "jurisdiction":
        eligible = [p for p in eligible if _covers_place(text, p)]
    # BM25 supplies the relevant passage. Check *all* applicable positions on that
    # issue, including those that happen to use different words from this question.
    hits = [p for p in ranked if p in eligible and p.topic in topics]
    original_language_hindi = any("\u0900" <= c <= "\u097f" for c in text)
    alternative = _local(lang, ("यह विकल्प सत्यापित नहीं हुआ।" if original_language_hindi else "Yeh alternative verify nahi hua."),
                         "This alternative has not been verified.", "இந்த மாற்று ஆதாரம் ஏற்கப்படுவது உறுதிப்படுத்தப்படவில்லை.")
    if not hits:
        message = alternative if kind == "alternative" else _local(
            lang, "लागू आधिकारिक स्रोत से इस बात की पुष्टि नहीं हुई।", "I could not verify this from an applicable official source.",
            "பொருந்தும் அதிகாரப்பூர்வ ஆதாரத்தில் இது உறுதிப்படுத்தப்படவில்லை.")
        return reply("unverified", message)
    ordered = hits + [p for p in eligible if p.topic in topics and p not in hits]
    best, conflict = _resolve(ordered)
    conflict_text = _local(lang, "लागू स्रोतों में अलग निर्देश हैं। यह विरोध अभी अनसुलझा है।",
                           "The applicable sources disagree. This conflict remains unresolved.",
                           "பொருந்தும் ஆதாரங்களின் வழிமுறைகள் முரண்படுகின்றன. இந்த முரண்பாடு இன்னும் தீரவில்லை.")
    if conflict:
        return reply("unresolved", conflict_text, conflict)

    assert best is not None
    sources = [best]
    paragraphs = [best.answer[lang]]
    if kind == "attestation":
        # Attesting a copy and bringing an original for verification are separate duties.
        originals = [p for p in eligible if p.topic in _ORIGINAL_TOPICS]
        if originals:
            qualifier, conflict = _resolve(originals)
            if conflict:
                return reply("unresolved", best.answer[lang] + " " + conflict_text, [best, *conflict])
            assert qualifier is not None
            sources.append(qualifier)
            paragraphs.append((qualifier.when_answering_attestation or {}).get(lang, qualifier.answer[lang]))
    if kind == "alternative" and not _listed_proof(text, best):
        return reply("unverified", alternative + " " + " ".join(paragraphs), sources)
    return reply("supported", " ".join(paragraphs), sources)
