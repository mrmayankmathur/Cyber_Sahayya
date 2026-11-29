from datetime import UTC, datetime
from io import BytesIO
import unicodedata

import pytest
from pypdf import PdfReader

from app.artifacts import DEMO_LABEL, render_artifacts
from app.models import DemoSession
from app.registry import load_workflow
from app.review import _review_payload


def complete_demo_payload(locale):
    workflow = load_workflow("income_certificate", "delhi.north.burari")
    values = dict(service=workflow.service_id, jurisdiction=workflow.jurisdiction_id,
                  applicant_name="கமலா தேவி" if locale == "ta-IN" else "कमला देवी",
                  address="गली ४, बुराड़ी", purpose="बेटी की छात्रवृत्ति",
                  income_owner="self", occupation="सिलाई", last_month_income_inr=12_000,
                  income_period="last month", income_frequency="monthly",
                  annual_family_income_inr=1_20_000, document_availability="UNKNOWN")
    fields = {key: {"type": workflow.fields[key], "confirmed": True, "value": value}
              for key, value in values.items()}
    return _review_payload(DemoSession(locale=locale, service_id=workflow.service_id,
                                       jurisdiction_id=workflow.jurisdiction_id, fields=fields))


def text_pages(data):
    return [" ".join(page.extract_text().split()) for page in PdfReader(BytesIO(data)).pages]


@pytest.mark.parametrize("locale", ["en-IN", "hi-IN", "ta-IN"])
def test_private_pdf_content_comes_from_frozen_review(locale):
    payload = complete_demo_payload(locale)
    lang = locale.split("-")[0]
    # Use a review-specific note to detect any replacement with today's service configuration.
    payload["official_coverage"][0]["label"][lang] += " QA-REVIEW-61"
    issued = datetime(2026, 11, 28, 20, tzinfo=UTC)
    reference = "DEMO-00000000-0000-4000-8000-000000000061"
    application, slip = render_artifacts(payload, reference, issued)
    pages = text_pages(application)
    assert all(DEMO_LABEL in page for page in pages)
    assert "12,000" not in pages[1] and "1,20,000" in pages[1]
    details = " ".join(pages[4:])
    assert "Cyber Sahayya" in details
    assert "₹12,000" in details and "₹1,20,000" in details and "15,000" not in details
    assert "QA-REVIEW-61" in details
    if locale == "en-IN":
        assert "Amount for this period ₹12,000" in details
        assert "Annual family income ₹1,20,000" in details
        # PDF readers may expand typographic ligatures and inter-glyph spacing differently.
        compact = "".join(unicodedata.normalize("NFKC", details).split())
        assert "Officialsectionsleftunfilled" in compact
        assert "Documentsintheofficialguidance" in compact and "Salaryslipsapplywhererelevant" in compact
    acknowledgement, = text_pages(slip)
    assert "Cyber Sahayya" in acknowledgement
    assert DEMO_LABEL in acknowledgement and reference in acknowledgement
    assert "29 Nov 2026" in acknowledgement
    assert not PdfReader(BytesIO(application)).get_fields()


def test_incomplete_snapshot_cannot_render():
    payload = complete_demo_payload("en-IN")
    payload.update(complete=False, missing_fields=["annual_family_income_inr"])
    with pytest.raises(ValueError, match="complete reviewed"):
        render_artifacts(payload, "DEMO-QA-62", datetime.now(UTC))
