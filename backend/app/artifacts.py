"""Fill the pinned Revenue form and produce a private demo slip from a reviewed payload."""

import base64
import hashlib
import os
from datetime import datetime
from functools import cache
from html import escape
from io import BytesIO
from zoneinfo import ZoneInfo

from playwright.sync_api import Page, sync_playwright
from pypdf import PdfReader, PdfWriter

from app import APP_NAME
from app.dialogue import display_value, localized
from app.number_words import number_words
from app.registry import FIXTURE_DIR


STATUS = "Demo draft taiyaar hai — government portal par submit nahi hua"
DEMO_LABEL = "DEMO DRAFT — NOT SUBMITTED"
FONT = '"Noto Sans", "Noto Sans Devanagari", "Noto Sans Tamil", sans-serif'


@cache
def _font_faces() -> str:
    # Explicit data URLs also give an offline host install the same shaping and glyphs as Compose.
    fonts = []
    for name in ("Noto Sans", "Noto Sans Devanagari", "Noto Sans Tamil"):
        path = FIXTURE_DIR / "fonts" / (name.replace(" ", "") + "-Regular.ttf")
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        fonts.append(f'@font-face{{font-family:"{name}";src:url(data:font/ttf;base64,{data}) format("truetype")}}')
    return "".join(fonts)


def _line(x: int, y: int, width: int, text: object) -> str:
    return (
        f'<span class="entry" style="left:{x}pt;top:{y}pt;width:{width}pt">'
        f'{escape(str(text))}</span>'
    )


def _overlay(page: Page, values: dict, area: dict, reference: str) -> PdfReader:
    # Coordinates in points from the top left of the pinned Letter-size scan.
    # Free-text present address and purpose are written beside the section headings.
    # Subdivision and district come from the reviewed routing fields; other address boxes stay blank.
    annual = values["annual_family_income_inr"]
    lines = [
        _line(205, 224, 230, values["applicant_name"])
        + _line(161, 376, 412, values["address"])
        + _line(163, 420, 112, area["subdivision"])
        + _line(438, 420, 115, area["district"])
        + _line(282, 555, 290, values["purpose"]),
        _line(344, 541, 204, display_value(annual, "en-IN").removeprefix("₹"))
        + _line(331, 555, 223, number_words(annual, "en-IN")),
        "",
        "",
    ]
    banner = f'<footer><span>{DEMO_LABEL}</span><span>{escape(reference)}</span></footer>'
    pages = "".join(f"<section>{line}{banner}</section>" for line in lines)
    page.set_content(f"""<!doctype html><meta charset="utf-8"><style>{_font_faces()}
        @page {{ size: letter; margin: 0; }}
        * {{ box-sizing: border-box; }}
        body {{ margin: 0; font-family: {FONT}; }}
        section {{ height: 792pt; position: relative; break-after: page; }}
        section:last-child {{ break-after: auto; }}
        .entry {{ position: absolute; white-space: nowrap; color: #083c6a; font-size: 9pt; line-height: 11pt; }}
        footer {{ position: absolute; left: 33pt; right: 30pt; bottom: 9pt;
                  display:flex; justify-content:space-between; color:#083c6a; font-size:9pt; }}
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
    @page {size:A4; margin:17mm 17mm 16mm}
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
    .annex {break-before:page}
    .notes {margin:5pt 0 0; padding:0; list-style:none}
    .notes li {padding:4pt 0; border-bottom:0.5pt solid #d5dedf; break-inside:avoid}
    .locator {color:#425962; margin-right:5pt; font-size:9pt}
    a {color:#164a59}
"""


def _sheet(page: Page, body: str) -> bytes:
    page.set_content(
        f'<!doctype html><meta charset="utf-8"><style>{_font_faces()}{_SHEET_CSS}'
        f'body {{font-family:{FONT}}} @page {{ @bottom-left {{content:"{DEMO_LABEL}";'
        f'font:8pt {FONT}; color:#164a59}} }}</style>{body}'
    )
    page.evaluate("document.fonts.ready")
    return page.pdf(prefer_css_page_size=True, print_background=True)


def _details(payload: dict, fields: dict, reference_line: str) -> str:
    locale = payload["locale"]
    lang = locale.split("-")[0]
    title = localized(locale, "आवेदन का विवरण", "Application details", "விண்ணப்ப விவரங்கள்")
    pieces = [f'<header><div class="brand">{APP_NAME}</div><h1>{title}</h1>'
              f'<p class="meta">{reference_line}</p></header>']
    sections = [
        (("routing", "form"), localized(locale, "आवेदन में दर्ज जानकारी", "Application entries", "விண்ணப்பப் பதிவுகள்")),
        (("supporting",), localized(locale, "कमाई का अलग विवरण", "Individual income details", "தனிப்பட்ட வருமான விவரங்கள்")),
        (("checklist",), localized(locale, "दस्तावेज़ की स्थिति", "Document checklist", "ஆவணத்தின் நிலை")),
    ]
    for roles, heading in sections:
        pieces.append(f"<h2>{heading}</h2><table>")
        for name in payload["field_order"]:
            spec = payload["field_mapping"][name]
            if spec["role"] not in roles or name not in fields:
                continue
            field = fields[name]
            value = field["value"]
            if field["type"] == "integer" or name in {
                "service", "jurisdiction", "document_availability", "income_owner", "income_period", "income_frequency",
            }:
                value = display_value(value, locale)
            origin = ""
            if field.get("origin") == "example_profile":
                origin = '<span class="profile">' + localized(locale, "उदाहरण प्रोफ़ाइल से", "From example profile", "மாதிரி விவரத்திலிருந்து") + "</span>"
            label = escape(spec["label"][lang])
            if spec["role"] == "form":
                label = escape(spec["section"].split(".", 1)[0]) + " · " + label
            pieces.append(f"<tr><th>{label}</th><td>{escape(str(value))}{origin}</td></tr>")
        pieces.append("</table>")
    notes = localized(locale, "फ़ॉर्म के शेष भाग और दस्तावेज़", "Unfilled sections and documents",
                      "நிரப்பப்படாத பகுதிகளும் ஆவணங்களும்")
    pieces.append(f'<header class="annex"><h1>{notes}</h1><p class="meta">{reference_line}</p></header>')
    for key, heading in (
        ("official_coverage", localized(locale, "फ़ॉर्म में खाली छोड़े गए भाग", "Official sections left unfilled",
                                       "படிவத்தில் நிரப்பப்படாத பகுதிகள்")),
        ("document_guidance", localized(locale, "सरकारी निर्देशों में दिए दस्तावेज़", "Documents in the official guidance",
                                        "அரசு வழிகாட்டுதலில் உள்ள ஆவணங்கள்")),
    ):
        pieces.append(f"<h2>{heading}</h2>")
        if key == "document_guidance":
            pieces.append("<p>" + localized(locale, "इस ड्राफ्ट के साथ कोई दस्तावेज़ संलग्न या सत्यापित नहीं हुआ है।",
                                            "No document has been attached or verified in this draft.",
                                            "இந்த வரைவுடன் ஆவணங்கள் இணைக்கப்படவில்லை அல்லது சரிபார்க்கப்படவில்லை.") + "</p>")
        pieces.append('<ul class="notes">')
        for note in payload[key]:
            source = payload["sources"][note["source"]]
            pieces.append(f'<li><a class="locator" href="{escape(source["url"], quote=True)}">'
                          f'{escape(note["section"])}</a> {escape(note["label"][lang])}</li>')
        pieces.append("</ul>")
    pieces.append("<h2>" + localized(locale, "स्रोत", "Sources", "ஆதாரங்கள்") + "</h2>")
    for key in dict.fromkeys(row["source"] for row in payload["official_coverage"] + payload["document_guidance"]):
        source = payload["sources"][key]
        pieces.append(f'<p class="reference"><a href="{escape(source["url"], quote=True)}">'
                      f'{escape(source["title"])}</a> · {escape(source["locator"])}</p>')
    return "".join(pieces)


def _render_slip(page: Page, payload: dict, reference: str, date: str) -> bytes:
    locale = payload["locale"]
    title = localized(locale, "डेमो पर्ची", "Demo acknowledgement slip", "மாதிரி ஒப்புகைச் சீட்டு")
    rows = (
        (localized(locale, "डेमो संदर्भ", "Demo reference", "மாதிரி குறிப்பு எண்"), reference),
        (localized(locale, "ड्राफ्ट तैयार होने की तारीख", "Draft prepared", "வரைவு தயாரான நேரம்"), date),
        (localized(locale, "सेवा", "Service", "சேவை"), display_value(payload["service_id"], locale)),
        (localized(locale, "क्षेत्र", "Jurisdiction", "பகுதி"), display_value(payload["jurisdiction_id"], locale)),
    )
    return _sheet(page,
        f'<header><div class="brand">{APP_NAME}</div><h1>{title}</h1></header>'
        f'<p class="status"><strong>{DEMO_LABEL}</strong></p>'
        + "<p>" + localized(locale, "डेमो मसौदा तैयार है। सरकारी पोर्टल पर जमा नहीं हुआ।",
                              "Demo draft ready. It has not been submitted to the government portal.",
                              "மாதிரி வரைவு தயாராக உள்ளது. அரசு இணையதளத்தில் சமர்ப்பிக்கப்படவில்லை.") + "</p>"
        + f'<p class="meta">{STATUS}</p><table>'
        + "".join(f'<tr><th>{label}</th><td>{escape(value)}</td></tr>' for label, value in rows) + '</table>'
    )


def render_artifacts(payload: dict, reference: str, issued_at: datetime) -> tuple[bytes, bytes]:
    """The caller authorizes the immutable snapshot. Both byte streams stay in memory."""
    if not payload["complete"] or payload["missing_fields"]:
        raise ValueError("A complete reviewed demo snapshot is required")
    template = (FIXTURE_DIR / "forms" / "delhi-income-2026-10.pdf").read_bytes()
    if payload["sources"]["form"]["sha256"] != hashlib.sha256(template).hexdigest():
        raise ValueError("The official template differs from the reviewed version")
    fields = {name: field for name, field in payload["fields"].items() if field["confirmed"]}
    values = {name: field["value"] for name, field in fields.items()}
    date = issued_at.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M IST")
    ref_line = f"Demo reference {escape(reference)} · {date}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        try:
            page = browser.new_page(offline=True)
            overlays = _overlay(page, values, payload["area"], reference)
            writer = PdfWriter()
            reader = PdfReader(BytesIO(template))
            for original, overlay in zip(reader.pages, overlays.pages, strict=True):
                writer.add_page(original).merge_page(overlay)
            details = _sheet(page, _details(payload, fields, ref_line))
            writer.append(PdfReader(BytesIO(details)))
            output = BytesIO()
            writer.write(output)
            return output.getvalue(), _render_slip(page, payload, reference, date)
        finally:
            browser.close()
