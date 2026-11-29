import re

import pytest

from app.dialogue import explicit_locale, plan_turn, yes_no
from app.field_values import field_value
from app.indian_numbers import amount_in_rupees
from app.registry import load_workflow
from app.review import review_summary
from app.spoken import tts_text


@pytest.fixture(scope="module")
def workflow():
    return load_workflow("income_certificate", "delhi.north.burari")


@pytest.mark.parametrize(("locale", "display", "speech"), [
    ("hi-IN", "रकम ₹18,750।", "रकम अठारह हज़ार सात सौ पचास रुपये।"),
    ("hi-IN", "₹१,२३,४५६", "एक लाख तेईस हज़ार चार सौ छप्पन रुपये"),
    ("en-IN", "Amount ₹1,03,050.", "Amount one lakh three thousand fifty rupees."),
    ("ta-IN", "₹17,500", "பதினேழாயிரத்து ஐந்நூறு ரூபாய்"),
    ("ta-IN", "₹1", "ஒரு ரூபாய்"),
    ("hi-IN", "₹1", "एक रुपया"),
    ("en-IN", "₹1", "one rupee"),
])
def test_spoken_currency(locale, display, speech):
    assert tts_text(display, locale) == speech


@pytest.mark.parametrize("reply", [
    "आवेदक का नाम — आशा देवी। क्या यह सही है?",
    "वर्तमान पता — House 7, Udaharan Gali, Burari। क्या यह सही है?",
    "₹15,000 sirf pichhle mahine ki kamai thi, ya har mahine lagbhag itni hoti hai?",
    "आवेदक का नाम — Deepak Kumar. क्या यह सही है?",
])
def test_hindi_voice_receives_native_script_and_no_digits(reply):
    spoken = tts_text(reply, "hi-IN")
    assert not re.search(r"[a-zA-Z\d₹]", spoken)
    assert re.search("[अ-ह]", spoken)


@pytest.mark.parametrize("phrase,expected", [
    ("17,500 ரூபாய்", 17_500),
    ("பதினெட்டு ஆயிரத்து எழுநூற்று ஐம்பது ரூபாய்", 18_750),
    ("பன்னிரண்டாயிரம்", 12_000),
    ("ஆயிரத்து இருநூற்று ஐம்பது ரூபாய்", 1250),
    ("கடந்த மாதம் ஆயிரம் ரூபாய் சம்பாதித்தேன்", 1000),
    ("பதினெடு ஆயிரம் ரூபாய்", None),
    ("एक लाख चालीस हज़ार रुपये", 140_000),
    ("पिछले महीने मैंने पचास रुपये कमाए।", 50),
    ("मेरी शुद्ध आय पचास रुपये थी।", 50),
    ("मैंने 5 हाजार रुपे कमाए,", 5000),
    ("बीस हाजार रुपये", 20_000),
    ("मेरी कमाई सत्रे हाजार पाज सो रुपे थी", None),
    ("पिछली महीने मैंने अथारे हदार साथ सो पचास रुपे कमाए.", None),
    ("கடந்த மாதம் 18 தெளிவில்லாதசொல் ரூபாய் சம்பாதித்தேன்", None),
])
def test_deterministic_numbers(phrase, expected):
    assert amount_in_rupees(phrase) == expected


@pytest.mark.parametrize("utterance,code", [
    ("Tamil", "ta-IN"), ("தமிழில் பேசுங்கள்", "ta-IN"), ("हिंदी में बोलिए", "hi-IN"),
    ("My English class costs 500 rupees", None), ("मैंने English क्लास से कमाया", None),
    ("தமிழ் பாடம் கற்பிக்கிறேன்", None),
])
def test_explicit_language_selection(utterance, code):
    assert explicit_locale(utterance) == code


def test_single_yes_no_confirmation():
    assert yes_no("ஆம்.") is True
    assert yes_no("नहीं।") is False
    assert yes_no("Tamil, not English") is None


def test_tamil_full_text_flow_and_correction(workflow):
    context, fields, locale = {}, {}, None
    for utterance in ("Tamil", "ஆம்", "ஆம்", "என் பெயர் கமலா தேவி", "ஆம்",
                      "மகளின் கல்வி உதவித்தொகைக்காக", "ஆம்", "என் முகவரி எண் 7, புராரி தெரு", "ஆம்",
                      "என்னுடைய வருமானம்", "ஆம்", "தையல்", "ஆம்",
                      "கடந்த மாதம் பதினெட்டு ஆயிரம் ரூபாய் சம்பாதித்தேன்",
                      "பதினெட்டு ஆயிரம் இல்லை, பதினேழு ஆயிரத்து ஐந்நூறு ரூபாய்",
                      "ஆம்", "ஆம்", "மாதந்தோறும்", "ஆம்", "ஒரு லட்சத்து இருபதாயிரம் ரூபாய்",
                      "ஆம்", "தெரியவில்லை", "ஆம்"):
        plan = plan_turn(workflow, fields, context, locale, utterance)
        assert plan.locale == "ta-IN"
        assert re.search(r"[\u0b80-\u0bff]", plan.text)
        if "இல்லை," in utterance:
            assert "₹17,500" in plan.text
            assert "பதினேழாயிரத்து ஐந்நூறு ரூபாய்" in tts_text(plan.text, plan.locale)
        fields.update(plan.fields)
        context, locale = plan.context, plan.locale
    assert context["phase"] == "AWAIT_REVIEW"
    for field in workflow.fields:
        assert fields[field]["confirmed"], field
    assert fields["applicant_name"]["value"] == "கமலா தேவி"
    assert fields["last_month_income_inr"]["value"] == 17_500
    assert fields["annual_family_income_inr"]["value"] == 120_000
    assert fields["document_availability"]["value"] == "UNKNOWN"
    review = {"locale": locale, "fields": fields, "field_order": list(fields),
              "field_mapping": {name: entry.model_dump() for name, entry in workflow.demo_fields.items()},
              "complete": True}
    assert "ஒப்புதல்" in review_summary(review)


def test_native_hindi_name_remains_exact_after_confirmation(workflow):
    context = {"phase": "COLLECT", "field": "applicant_name", "previous_question": "आपका नाम क्या है?"}
    plan = plan_turn(workflow, {}, context, "hi-IN", "मेरा नाम कमला देवी है।")
    assert plan.fields["applicant_name"]["value"] == "कमला देवी"
    assert "कमला देवी" in tts_text(plan.text, plan.locale)
    yes = plan_turn(workflow, plan.fields, plan.context, "hi-IN", "हाँ।")
    assert yes.fields["applicant_name"]["confirmed"]


def test_incomplete_spoken_amount_repeats_the_pending_field(workflow):
    name = "last_month_income_inr"
    fields = {name: {"type": "integer", "value": 12_000, "confirmed": False}}
    ctx = {"phase": "COLLECT", "field": name, "awaiting_confirmation": name, "previous_question": "₹12,000?"}
    for proposal in (None, {"intent": "propose_field", "field": name, "value": 50, "evidence": "पचास"}):
        result = plan_turn(workflow, fields, ctx, "hi-IN", "पिछली महीने मैंने अथारे हदार साथ सो पचास रुपे कमाए.", proposal)
        assert result.fields == {} and result.action == "clarify"


def test_uncertain_tamil_field_value_is_not_a_name():
    assert field_value("applicant_name", "தெரியவில்லை") is None
    assert field_value("applicant_name", "௫௬௩") is None
