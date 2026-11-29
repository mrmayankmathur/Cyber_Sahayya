"""Fill the pinned Revenue form and produce a private demo slip from a reviewed payload."""

import hashlib
import os
from datetime import datetime
from html import escape
from io import BytesIO
from zoneinfo import ZoneInfo

from playwright.sync_api import Page, sync_playwright
from pypdf import PdfReader, PdfWriter

from app.dialogue import display_value, localized
from app.number_words import number_words
from app.registry import FIXTURE_DIR, Workflow, load_workflow


STATUS = "Demo draft taiyaar hai — government portal par submit nahi hua"
FONT = '"Noto Sans", "Noto Sans Devanagari", "Noto Sans Tamil", "Kohinoor Devanagari", sans-serif'
def _line(x: int, y: int, width: int, text: object) -> str:
    return (
        f'<span class="entry" style="left:{x}pt;top:{y}pt;width:{width}pt">'
        f'{escape(str(text))}</span>'
    )


def _overlay(page: Page, values: dict, reference: str) -> PdfReader:
    # Coordinates in points from the top left of the pinned Letter-size scan.
    # Free-text present address and purpose are written beside the section headings.
    # The component boxes and purpose checkboxes require facts this demo does not collect.
    annual = values["annual_family_income_inr"]
    lines = [
        _line(205, 224, 230, values["applicant_name"])
        + _line(161, 376, 412, values["address"])
        + _line(282, 555, 290, values["purpose"]),
        _line(344, 541, 204, display_value(annual, "en-IN").removeprefix("₹"))
        + _line(331, 555, 223, number_words(annual, "en-IN")),
        "",
        "",
    ]
    banner = f'<footer>DEMO DRAFT · Not submitted to government · {escape(reference)}</footer>'
    pages = "".join(f"<section>{line}{banner}</section>" for line in lines)
    page.set_content(f"""<!doctype html><meta charset="utf-8"><style>
        @page {{ size: letter; margin: 0; }}
        * {{ box-sizing: border-box; }}
        body {{ margin: 0; font-family: {FONT}; }}
        section {{ height: 792pt; position: relative; break-after: page; }}
        section:last-child {{ break-after: auto; }}
        .entry {{ position: absolute; white-space: nowrap; color: #083c6a; font-size: 9pt; line-height: 11pt; }}
        footer {{ position: absolute; left: 33pt; right: 30pt; bottom: 8pt;
                  color: #083c6a; font-size: 8pt; font-weight: 600; }}
        </style>{pages}""")
    # Measure shaped Unicode glyphs in Chromium, including mixed-script names and addresses.
    # The attached sheet always preserves the full reviewed text.
    page.evaluate("""async () => {
        await document.fonts.ready;
        for (const el of document.querySelectorAll('.entry'))
            if (el.scrollWidth > el.clientWidth) el.textContent = 'See attached demo details';
    }""")
    return PdfReader(BytesIO(page.pdf(prefer_css_page_size=True)))


_SHEET_CSS = """
    @page {size:A4; margin:18mm 18mm 17mm}
    * {box-sizing:border-box}
    body {margin:0; color:#182b36; font-size:10pt; line-height:1.45}
    header {border-bottom:1.5pt solid #164a59; padding-bottom:10pt; margin-bottom:14pt}
    h1 {font-size:23pt; font-weight:650; margin:6pt 0 2pt; line-height:1.22}
    h2 {font-size:13pt; margin:17pt 0 4pt; color:#164a59; break-after:avoid}
    p {margin:5pt 0}
    .brand {font-size:10pt; font-weight:650; color:#164a59}
    .meta, .reference {font-size:9pt; color:#425962}
    .status {background:#edf5f3; padding:9pt 12pt; color:#164a59; margin:9pt 0 15pt}
    table {border-collapse:collapse; width:100%; table-layout:fixed}
    th,td {text-align:left; padding:6pt 3pt; border-bottom:0.5pt solid #c6d2d5;
           vertical-align:top; overflow-wrap:anywhere; white-space:pre-wrap}
    th {font-size:9pt; font-weight:550; width:40%; color:#3d505b}
    tr {break-inside:avoid}
    .profile {display:block; font-size:8pt; color:#51656b}
"""


def _sheet(page: Page, body: str) -> bytes:
    page.set_content(
        f'<!doctype html><meta charset="utf-8"><style>{_SHEET_CSS}'
        f'body {{font-family:{FONT}}}</style>{body}'
    )
    page.evaluate("document.fonts.ready")
    return page.pdf(prefer_css_page_size=True, print_background=True)


def _details(workflow: Workflow, fields: dict, lang: str, reference_line: str) -> str:
    locale = {"hi": "hi-IN", "ta": "ta-IN", "en": "en-IN"}[lang]
    title = localized(locale, "आवेदन का विवरण", "Application details", "விண்ணப்ப விவரங்கள்")
    pieces = [f'<header><div class="brand">Nagrik Saathi</div><h1>{title}</h1>'
              f'<p class="meta">{reference_line}</p></header>']
    sections = [
        (("routing", "form"), localized(locale, "आवेदन में दर्ज जानकारी", "Application entries", "விண்ணப்பப் பதிவுகள்")),
        (("supporting",), localized(locale, "कमाई का अलग विवरण", "Individual income details", "தனிப்பட்ட வருமான விவரங்கள்")),
        (("checklist",), localized(locale, "दस्तावेज़ की स्थिति", "Document checklist", "ஆவணத்தின் நிலை")),
    ]
    for roles, heading in sections:
        pieces.append(f"<h2>{heading}</h2><table>")
        for name, spec in workflow.demo_fields.items():
            if spec.role not in roles or name not in fields:
                continue
            field = fields[name]
            value = field["value"]
            if spec.type == "integer" or name in {
                "service", "jurisdiction", "document_availability", "income_owner", "income_period", "income_frequency",
            }:
                value = display_value(value, locale)
            origin = ""
            if field.get("origin") == "example_profile":
                origin = '<span class="profile">' + localized(locale, "उदाहरण प्रोफ़ाइल से", "From example profile", "மாதிரி விவரத்திலிருந்து") + "</span>"
            label = escape(spec.label[lang])
            if spec.role == "form":
                label = escape(spec.section.split(".", 1)[0]) + " · " + label
            pieces.append(f"<tr><th>{label}</th><td>{escape(str(value))}{origin}</td></tr>")
        pieces.append("</table>")
    pieces.append(f'<p class="reference">{escape(workflow.version)} · {escape(workflow.source_version)}</p>')
    return "".join(pieces)


def render_artifacts(payload: dict, reference: str, issued_at: datetime) -> tuple[bytes, bytes]:
    """Render only approved, confirmed values. No files containing citizen data are written by the app."""
    workflow = load_workflow(payload["service_id"], payload["jurisdiction_id"])
    template = (FIXTURE_DIR / "forms" / "delhi-income-2026-10.pdf").read_bytes()
    if workflow.sources["form"].sha256 != hashlib.sha256(template).hexdigest():
        raise ValueError("The configured official application template has changed")
    if workflow.config_hash != payload["config_hash"]:
        raise ValueError("Review the current workflow before rendering")
    fields = {name: field for name, field in payload["fields"].items() if field["confirmed"]}
    if any(spec.required and name not in fields for name, spec in workflow.demo_fields.items()):
        raise ValueError("The reviewed demo application has unconfirmed fields")
    values = {name: field["value"] for name, field in fields.items()}
    locale = payload["locale"]
    lang = locale.split("-")[0]
    date = issued_at.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M IST")
    ref_line = f"Demo reference {escape(reference)} · {date}"
    title = localized(locale, "डेमो पर्ची", "Demo acknowledgement slip", "மாதிரி ஒப்புகைச் சீட்டு")
    slip = (
        f'<header><div class="brand">Nagrik Saathi</div><h1>{title}</h1></header>'
        f'<p class="status">{STATUS}</p>'
        + "<p>" + localized(locale, "डेमो मसौदा तैयार है। सरकारी पोर्टल पर जमा नहीं हुआ।",
                              "Demo draft ready. It has not been submitted to the government portal.",
                              "மாதிரி வரைவு தயாராக உள்ளது. அரசு இணையதளத்தில் சமர்ப்பிக்கப்படவில்லை.") + "</p>"
        + f'<p>{ref_line}</p>'
        f'<h2>{localized(locale, "आवेदक", "Applicant", "விண்ணப்பதாரர்")}</h2><p>{escape(str(values["applicant_name"]))}</p>'
        f'<h2>{localized(locale, "सेवा और क्षेत्र", "Service and jurisdiction", "சேவையும் பகுதியும்")}</h2>'
        f'<p>{display_value(workflow.service_id, locale)} · {display_value(workflow.jurisdiction_id, locale)}</p>'
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            page = browser.new_page(offline=True)
            overlays = _overlay(page, values, reference)
            writer = PdfWriter()
            reader = PdfReader(BytesIO(template))
            for original, overlay in zip(reader.pages, overlays.pages, strict=True):
                writer.add_page(original).merge_page(overlay)
            details = _sheet(page, _details(workflow, fields, lang, ref_line))
            writer.append(PdfReader(BytesIO(details)))
            output = BytesIO()
            writer.write(output)
            return output.getvalue(), _sheet(page, slip)
        finally:
            browser.close()
