import socket
from datetime import date

import pytest

from app.knowledge import Corpus, answer_rule_question, load_corpus, rank_bm25


BURARI = "delhi.north.burari"
INCOME = "income_certificate"
PROOF = "delhi-income-family-proof"
ORDER = "delhi-income-self-attestation"
ORIGINALS = "delhi-income-originals"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def denied(*args, **kwargs):
        pytest.fail("Rule lookup attempted a network connection")
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)


def ask(question, service=INCOME, jurisdiction=BURARI, locale="en-IN", **kwargs):
    return answer_rule_question(question, service=service, jurisdiction=jurisdiction, locale=locale,
                                as_of=date(2026, 11, 29), **kwargs)


def citation_ids(answer):
    return [source.id for source in answer.citations]


@pytest.mark.parametrize(("query", "locale", "qualifier"), [
    ("Salary slip nahi hai", "hi-IN", "जहाँ"),
    ("मेरे पास वेतन पर्ची नहीं है", "hi-IN", "जहाँ"),
    ("Tankhwa ki slip nahi hai", "hi-IN", "जहाँ"),
    ("I have no payslip", "en-IN", "where they apply"),
    ("சம்பளச் சீட்டு இல்லை", "ta-IN", "பொருந்தும்"),
])
def test_missing_payslip_explains_qualified_family_income_rule(query, locale, qualifier):
    answer = ask(query, locale=locale)
    assert answer.status == "supported"
    assert qualifier in answer.text
    assert citation_ids(answer) == [PROOF]
    assert answer.citations[0].section and answer.citations[0].checked_on
    assert answer.citations[0].source_url.startswith("https://edistrict.delhi.gov.in/")


@pytest.mark.parametrize("query", [
    "Kya officer se attest karana hai?", "क्या अधिकारी से अटेस्ट कराना है",
    "Do I need an officer's signature?", "गेजेटेड अफसर से दस्तखत ज़रूरी हैं?",
    "क्या 20000 रुपये की आय पर अधिकारी के हस्ताक्षर चाहिए",
])
def test_effective_order_supersedes_undated_web_instruction(query):
    answer = ask(query)
    assert answer.status == "supported"
    assert citation_ids(answer) == [ORDER, ORIGINALS]
    assert answer.citations[0].effective_date == date(2015, 12, 1)
    assert "sign your own" in answer.text
    assert "original signed declaration" in answer.text
    assert "counter check" in answer.text


@pytest.mark.parametrize("query", [
    "Kya mere client ka WhatsApp message proof chalega?", "क्या मेरे ग्राहक का व्हाट्सऐप मैसेज प्रमाण चलेगा?",
    "Kya bank statement chalega?", "Can I use a client letter?", "Kya bank statement se kaam ho jayega?",
    "क्या राशन कार्ड चलेगा?", "Can I use a rent agreement instead of my salary slip?",
    "Salary slip nahi hai, kya bank statement de sakta hoon?",
])
def test_substitutes_need_explicit_evidence(query):
    answer = ask(query, locale="hi-IN")
    assert answer.status == "unverified"
    assert answer.text.startswith(("Yeh alternative verify nahi hua.", "यह विकल्प सत्यापित नहीं हुआ।"))
    assert set(citation_ids(answer)) <= {PROOF}


def test_listed_items_are_scoped_to_the_right_service():
    assert ask("Can I use a salary slip as proof?").status == "supported"
    income = ask("Can I use Form 16 as proof?")
    assert income.status == "unverified"
    assert not any(source.service == "obc_certificate" for source in income.citations)
    assert "OBC" not in income.text
    obc = ask("Can I use Form 16 as proof?", service="obc_certificate")
    assert obc.status == "supported"
    assert citation_ids(obc) == ["delhi-obc-family-proof"]


def test_scope_lookup_and_specific_jurisdiction_subject():
    assert citation_ids(ask("Which district is Burari in?")) == ["delhi-burari-north"]
    assert citation_ids(ask("Is Burari in North Delhi?")) == ["delhi-burari-north"]
    assert citation_ids(ask("Which district am I in?")) == ["delhi-burari-north"]
    assert ask("Which district am I in?", jurisdiction="delhi").status == "unverified"
    assert ask("Which district am I in?", jurisdiction="delhi.north.narela").status == "unverified"
    assert not ask("Which district is Mumbai in?").citations
    assert not ask("Is officer attestation necessary in Pune?").citations
    assert citation_ids(ask("Salary slip nahi hai", jurisdiction="delhi")) == [PROOF]
    assert not ask("Salary slip nahi hai", jurisdiction="karnataka").citations


def test_missing_context_and_standalone_question():
    answer = ask("Salary slip nahi hai", service=None, jurisdiction=None)
    assert answer.status == "needs_context" and "service" in answer.text
    assert ask("Salary slip nahi hai", jurisdiction=None).status == "needs_context"
    assert citation_ids(ask("For a Delhi income certificate, do my documents need attestation?",
                            service=None, jurisdiction=None)) == [ORDER, ORIGINALS]
    assert not ask("Do I need attestation for my domicile certificate?").citations


def test_answer_only_supported_subjects():
    assert citation_ids(ask("Why do you need my address?")) == ["delhi-income-present-address"]
    assert citation_ids(ask("Can I submit my original documents online?")) == [ORIGINALS]
    assert citation_ids(ask("What is annual family income?")) == ["delhi-income-family-total"]
    assert citation_ids(ask("How do I prove my annual family income?")) == [PROOF]
    for query in ["How many days will it take?", "Do I need a stamp on my income certificate?",
                  "क्या हस्ताक्षर करवाने के लिए जाना होगा", "What proof of identity is required?",
                  "What are the documents for proving residence?", "What documents do I need?"]:
        answer = ask(query)
        assert answer.status == "unverified" and not answer.citations


@pytest.mark.parametrize("query", [
    "haan", "Meri income 12000 thi", "my income proof is available", "income proof nahi hai",
    "I need an income certificate", "मैं बुराड़ी से हूँ", "Where I live is 15 Burari road",
])
def test_ordinary_inputs_leave_control_to_workflow(query):
    assert ask(query) is None


def test_conflicting_orders_need_comparable_effective_date_and_scope():
    corpus = load_corpus()
    current = next(p for p in corpus.excerpts if p.id == ORDER)
    other = current.model_copy(update={"id": "test-other", "position": "other"})

    def compare(a, b):
        return ask("Do I need attestation?", corpus=Corpus(version="test", excerpts=(a, b)))

    for change in ({}, {"effective_date": None}, {"scope": BURARI, "effective_date": date(2014, 1, 1)}):
        result = compare(current, other.model_copy(update=change))
        assert result.status == "unresolved"
        assert set(citation_ids(result)) == {current.id, other.id}
    newer = other.model_copy(update={"effective_date": date(2020, 1, 1)})
    assert citation_ids(compare(current, newer)) == [other.id]
    for change in ({"review_status": "pending"}, {"review_status": "withdrawn"}, {"scope": "goa"},
                   {"service": "obc_certificate"}, {"valid_until": date(2025, 1, 1)},
                   {"effective_date": date(2030, 1, 1)}):
        assert citation_ids(compare(current, newer.model_copy(update=change))) == [current.id]
    newer_page = other.model_copy(update={"source_type": "service_page", "effective_date": None,
                                         "publication_date": date(2020, 1, 1)})
    assert citation_ids(compare(current, newer_page)) == [current.id]


def test_bm25_uses_term_frequency_and_hindi_aliases():
    doc = load_corpus().excerpts[0]
    # Hold document length constant to isolate BM25's term-frequency score.
    a = doc.model_copy(update={"id": "one", "excerpt": "salary slip dog cat"})
    b = doc.model_copy(update={"id": "two", "excerpt": "salary slip salary slip dog"})
    assert [p.id for p in rank_bm25("तनख्वाह की पर्ची", [a, b])] == ["two", "one"]
