import pytest

from app.dialogue import plan_turn
from app.indian_numbers import amount_in_rupees
from app.registry import load_workflow


@pytest.fixture(scope="module")
def workflow():
    return load_workflow("income_certificate", "delhi.north.burari")


@pytest.mark.parametrize(("utterance", "amount"), [
    ("₹१,२३,४५६", 123_456), ("बारह हज़ार", 12_000), ("एक लाख बीस हज़ार", 120_000),
    ("one lakh twenty-five thousand six hundred and forty", 125_640),
    ("1.25 lakh", 125_000), ("15k", 15_000), ("zero", 0),
    ("₹12,000 or ₹15,000", None), ("1,0,00", None), ("0.50", None),
    ("15000 dollars", None), ("15%", None), ("-12000", None),
    ("roughly 15 to 20 thousand", None), ("10 boxes and 2 bags", None),
])
def test_indian_amounts(utterance, amount):
    assert amount_in_rupees(utterance) == amount


def collecting(field):
    return {"phase": "COLLECT", "field": field, "awaiting_confirmation": None,
            "previous_question": f"Question about {field}?"}


@pytest.mark.parametrize("utterance", [
    "I live in Burari and I need an income certificate for my daughter's scholarship",
    "Main Burari se hoon, mujhe beti ki scholarship ke liye aay praman patra banwana hai",
    "मैं बुराड़ी में रहती हूँ। मुझे बेटी की छात्रवृत्ति के लिए आय प्रमाण पत्र चाहिए।",
    "நான் புராரியில் வசிக்கிறேன், எனக்கு வருமானச் சான்றிதழ் வேண்டும்",
    "Income certificate, Burari",
])
def test_service_and_residence_in_one_turn(workflow, utterance):
    plan = plan_turn(workflow, {}, collecting("service"), "hi-IN", utterance)
    assert {key: value["value"] for key, value in plan.fields.items()} == {
        "service": workflow.service_id, "jurisdiction": workflow.jurisdiction_id,
    }
    assert plan.context["field"] == "applicant_name"


@pytest.mark.parametrize("utterance", [
    "Do I need an income certificate?", "Mujhe domicile certificate chahiye",
    "I need an income certificate and a domicile certificate", "Scholarship ke liye kuch karna hai",
])
def test_unclear_or_unsupported_goals_do_not_assert_a_service(workflow, utterance):
    plan = plan_turn(workflow, {}, collecting("service"), "hi-IN", utterance)
    assert not plan.fields and plan.context["field"] == "service"


@pytest.mark.parametrize("utterance", [
    "North Delhi", "Dwarka", "Burari or Rohini", "Burari nahi, Rohini", "I do not live in Burari",
    "My daughter studies in Burari", "मेरी बेटी बुराड़ी में रहती है", "I live in Burari, Punjab",
])
def test_unresolved_locality_never_selects_the_demo_area(workflow, utterance):
    fields = {"service": {"value": workflow.service_id, "confirmed": True, "type": "text"}}
    plan = plan_turn(workflow, fields, collecting("jurisdiction"), "hi-IN", utterance)
    assert not plan.fields and plan.context["field"] == "jurisdiction"


def test_legacy_leading_question_cannot_route_on_yes(workflow):
    context = {"phase": "COLLECT", "field": "service", "awaiting_confirmation": "service",
               "previous_question": "Do you want an income certificate?"}
    plan = plan_turn(workflow, {}, context, "en-IN", "yes")
    assert plan.fields == {} and plan.context["awaiting_confirmation"] is None
    assert plan.text == "What would you like help with?"


@pytest.mark.parametrize(("utterance", "field"), [
    ("Burari nahi, Rohini", "jurisdiction"),
    ("मैं बुराड़ी में नहीं रहती, मैं नोएडा में रहती हूँ", "jurisdiction"),
    ("I live in Noida, not Burari", "jurisdiction"),
    ("Main Burari mein nahi, Noida mein rehti hoon", "jurisdiction"),
    ("Mujhe aay praman patra nahi, domicile certificate chahiye", "service"),
])
def test_negated_previous_scope_reopens_routing_instead_of_writing_a_name(workflow, utterance, field):
    fields = plan_turn(workflow, {}, collecting("service"), "en-IN", "Income certificate, Burari").fields
    edit = plan_turn(workflow, fields, collecting("applicant_name"), "hi-IN", utterance)
    assert set(edit.fields) == {field} and edit.fields[field]["confirmed"] is False
    assert edit.context["field"] == field and edit.context["awaiting_confirmation"] is None
    assert not plan_turn(workflow, fields | edit.fields, edit.context, "hi-IN", "haan").fields


def test_controls_keep_the_pending_field_and_do_not_edit(workflow):
    pending = collecting("last_month_income_inr")
    fields = {}
    initial = plan_turn(workflow, fields, pending, "hi-IN", "Main silai karti hoon. Pichhle mahine pandrah hazaar kamaye.")
    fields.update(initial.fields)
    assert set(initial.fields) == {"occupation", "income_period", "last_month_income_inr"}
    assert "income_frequency" not in fields
    for command in ("phir bolo", "samjhao", "क्रिकेट का स्कोर क्या है?"):
        result = plan_turn(workflow, fields, initial.context, "hi-IN", command)
        assert result.fields == {} and result.context == initial.context
    paused = plan_turn(workflow, fields, initial.context, "hi-IN", "pause")
    assert paused.context["phase"] == "PAUSED"
    assert not plan_turn(workflow, fields, paused.context, "hi-IN", "haan").fields
    resumed = plan_turn(workflow, fields, paused.context, "hi-IN", "jaari rakho")
    assert resumed.context == initial.context
    english = plan_turn(workflow, fields, resumed.context, "hi-IN", "switch to English")
    assert english.locale == "en-IN" and "How often" in english.text
    assert english.context["field"] == "income_frequency" and english.context["awaiting_confirmation"] is None
    assert not plan_turn(workflow, fields, english.context, english.locale, "yes").fields


@pytest.mark.parametrize("utterance, field", [
    ("My bus is number 42", "last_month_income_inr"),
    ("My family income was ₹15,000 last month", "annual_family_income_inr"),
    ("Salary slip nahi hai", "document_availability"),
    ("I don't know", "applicant_name"),
    ("Aaj mausam kaisa hai", "applicant_name"),
])
def test_ambiguous_or_unrelated_facts_do_not_fill_fields(workflow, utterance, field):
    result = plan_turn(workflow, {}, collecting(field), "en-IN", utterance)
    assert not result.fields
    assert result.action == ("unanswered_question" if utterance == "Aaj mausam kaisa hai" else "clarify")


@pytest.mark.parametrize(("field", "utterance"), [
    ("last_month_income_inr", "क्या 20000 रुपये की आय पर अधिकारी के हस्ताक्षर चाहिए"),
    ("purpose", "क्या हस्ताक्षर करवाने के लिए जाना होगा"),
    ("applicant_name", "mera naam kya likhna hai"),
    ("last_month_income_inr", "If I earn 20000 may I apply"),
    ("purpose", "Should I go to an office for a scholarship"),
    ("applicant_name", "இதற்கு என் பெயர் தேவையா"),
    ("income_owner", "இதைச் செய்ய நான் போகணுமா"),
    ("document_availability", "Can you change my document to available if I find it later?"),
])
def test_informational_questions_preserve_every_field_and_pending_prompt(workflow, field, utterance):
    fields = {"applicant_name": {"type": "text", "value": "Asha Udaharan", "confirmed": True}}
    context = collecting(field)
    suggestion = {"intent": "propose_field", "field": field, "value": 20000, "evidence": "20000"}
    plan = plan_turn(workflow, fields, context, "hi-IN", utterance, suggestion)
    assert not plan.fields and plan.context == context and plan.action == "unanswered_question"
    assert not plan_turn(workflow, {}, {}, "hi-IN", utterance).fields


def test_polite_actions_can_review_and_replace_fields(workflow):
    fields = {"last_month_income_inr": {"type": "integer", "value": 10000, "confirmed": True}}
    context = collecting("income_period")
    assert plan_turn(workflow, fields, context, "en-IN", "Could you show me my summary?").action == "review"
    changed = plan_turn(workflow, fields, context, "en-IN", "Can you change my income to 20000?")
    assert changed.fields["last_month_income_inr"]["value"] == 20000 and changed.action == "corrected"


def test_rejected_or_edited_field_retains_value_but_needs_confirmation(workflow):
    name = {"type": "text", "value": "Asha Udaharan", "confirmed": True}
    review = {"phase": "REVIEW", "awaiting_confirmation": "final_approval", "previous_question": "Approve?"}
    edit = plan_turn(workflow, {"applicant_name": name}, review, "en-IN", "change my name")
    assert edit.fields["applicant_name"] == {**name, "confirmed": False}
    assert edit.context["field"] == "applicant_name"
    assert not edit.context["awaiting_confirmation"]
    assert not plan_turn(workflow, edit.fields, edit.context, "en-IN", "yes").fields


def test_lowercase_name_is_read_back_before_assignment(workflow):
    candidate = plan_turn(workflow, {}, collecting("applicant_name"), "hi-IN", "asha kumari")
    assert candidate.fields == {} and "asha kumari" in candidate.text
    confirmed = plan_turn(workflow, {}, candidate.context, "hi-IN", "haan")
    assert confirmed.fields == {"applicant_name": {"type": "text", "value": "asha kumari", "confirmed": True}}


def test_correct_only_the_named_part_of_a_previous_address(workflow):
    fields = {"address": {"type": "text", "value": "House 1, Gali 4, Burari", "confirmed": True}}
    changed = plan_turn(workflow, fields, collecting("income_period"), "hi-IN", "Gali 4 nahi, Gali 5")
    assert changed.fields["address"]["value"] == "House 1, Gali 5, Burari"
    assert changed.fields["address"]["confirmed"] is True


def test_malformed_ungrounded_and_privileged_proposals_produce_no_patch(workflow):
    ctx = collecting("applicant_name")
    for proposal in ("invalid JSON", {"fields": 17},
                     {"intent": "approve", "field": "applicant_name", "value": "Asha", "evidence": "Asha"},
                     {"intent": "propose_field", "field": "applicant_name", "value": "Asha", "evidence": "Asha"}):
        result = plan_turn(workflow, {}, ctx, "hi-IN", "cricket ka score batao", proposal)
        assert result.fields == {} and result.action == "clarify"


@pytest.mark.parametrize(("first", "correction"), [
    ("Meri income 1 lakh hai", "Nahi meri income 1 lakh 20 hazaar hai mahine ki"),
    ("मेरी इनकम 1 लाख है।", "नहीं, मेरी इनकम एक लाख बीस हज़ार है महीने की।"),
    ("My income is one lakh", "Actually my income is one lakh twenty thousand a month"),
])
def test_volunteered_income_then_spoken_rate_correction(workflow, first, correction):
    # The citizen can give income while the assistant is asking for a different field.
    initial = plan_turn(workflow, {}, collecting("applicant_name"), "hi-IN", first)
    assert initial.fields["last_month_income_inr"] == {"type": "integer", "value": 100_000, "confirmed": True}
    assert initial.fields["income_owner"]["value"] == "self"
    assert "income_period" not in initial.fields and "income_frequency" not in initial.fields
    assert initial.context["field"] == "income_period" and initial.context["awaiting_confirmation"] is None
    assert "₹1,00,000" in initial.text and "साल" in initial.text and initial.text.count("?") == 1
    repeated = plan_turn(workflow, initial.fields, initial.context, "hi-IN", "phir bolo")
    assert not repeated.fields and repeated.text == initial.text
    corrected = plan_turn(workflow, initial.fields, initial.context, "hi-IN", correction)
    assert corrected.action == "corrected" and "₹1,20,000" in corrected.text
    assert corrected.fields["last_month_income_inr"]["value"] == 120_000
    assert corrected.fields["income_period"]["value"] == "one month"
    assert corrected.fields["income_frequency"]["value"] == "monthly"
    assert "annual_family_income_inr" not in corrected.fields
    assert all(f["confirmed"] for f in corrected.fields.values())
    assert corrected.context["field"] not in {"last_month_income_inr", "income_period", "income_frequency"}


@pytest.mark.parametrize(("phrase", "expected"), [
    ("One month", "one month"), ("एक महीना", "one month"), ("ஒரு மாதம்", "one month"),
    ("One year", "one year"), ("एक साल", "one year"), ("ஒரு ஆண்டு", "one year"),
])
def test_named_duration_alone_does_not_assume_recurring_income(workflow, phrase, expected):
    fields = {"last_month_income_inr": {"type": "integer", "value": 12345, "confirmed": True}}
    reply = plan_turn(workflow, fields, collecting("income_period"), "hi-IN", phrase)
    assert reply.fields == {"income_period": {"type": "text", "value": expected, "confirmed": True}}
    assert reply.context["field"] == "income_frequency"


def test_individual_annual_amount_stays_separate_from_household_total(workflow):
    individual = plan_turn(workflow, {}, collecting("annual_family_income_inr"), "hi-IN", "Meri income saal ki 1 lakh hai")
    assert individual.fields["last_month_income_inr"]["value"] == 100_000
    assert "annual_family_income_inr" not in individual.fields
    family = plan_turn(workflow, individual.fields, individual.context, "hi-IN", "पूरे परिवार की सालाना आय दो लाख रुपये है।")
    assert family.fields == {"annual_family_income_inr": {"type": "integer", "value": 200_000, "confirmed": True}}


@pytest.mark.parametrize("text", [
    "Meri income 1 lakh hai pichhle teen mahine ki", "मेरी आय 1 लाख है पिछले तीन महीने की",
    "My income for the last three months was one lakh",
])
def test_explicit_longer_income_period_preserves_duration_and_amount(workflow, text):
    reply = plan_turn(workflow, {}, collecting("last_month_income_inr"), "hi-IN", text)
    assert reply.fields["last_month_income_inr"]["value"] == 100_000
    assert reply.fields["income_period"]["value"] == "last 3 months"
    assert "income_frequency" not in reply.fields


@pytest.mark.parametrize("text", ["saaransh sunao", "saaransh bolo", "सारांश सुनाओ", "मेरा सारांश सुनाइए"])
def test_direct_spoken_request_opens_review(workflow, text):
    reply = plan_turn(workflow, {}, collecting("income_period"), "hi-IN", text)
    assert reply.action == "review" and not reply.fields
