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
    assert english.locale == "en-IN" and "Is that correct?" in english.text
    assert english.context["awaiting_confirmation"] == "last_month_income_inr"
    confirmed = plan_turn(workflow, fields, english.context, english.locale, "yes")
    assert list(confirmed.fields) == ["last_month_income_inr"]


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
    assert result.action == "clarify"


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
    assert changed.fields["address"]["confirmed"] is False


def test_malformed_ungrounded_and_privileged_proposals_produce_no_patch(workflow):
    ctx = collecting("applicant_name")
    for proposal in ("invalid JSON", {"fields": 17},
                     {"intent": "approve", "field": "applicant_name", "value": "Asha", "evidence": "Asha"},
                     {"intent": "propose_field", "field": "applicant_name", "value": "Asha", "evidence": "Asha"}):
        result = plan_turn(workflow, {}, ctx, "hi-IN", "cricket ka score batao", proposal)
        assert result.fields == {} and result.action == "clarify"
