"""Exercise the running mobile UI with Playwright and inspect both downloaded PDFs."""

import argparse
import json
import os
import platform
import re
import tempfile
import wave
from io import BytesIO
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader
from summary_playback import check_summary_playback


def official_sources_check(browser, url):
    """A fresh mobile session discovers its route, answers a rule question and resumes intake."""
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    wait_turn = lambda response: response.url.endswith("/v1/voice-turns") and response.request.method == "POST"

    def say(text):
        page.get_by_role("textbox", name="Your answer").fill(text)
        with page.expect_response(wait_turn) as sent:
            page.get_by_role("button", name="Send answer").click()
        assert sent.value.ok, sent.value.status
        turn = sent.value.json()
        expect(page.locator(".voice-core h2")).to_have_text(turn["display_text"])
        return turn

    try:
        page.goto(url)
        with page.expect_response(wait_turn) as selection:
            page.get_by_role("button", name="हिन्दी", exact=True).click()
        assert "क्या करवाना चाहते" in selection.value.json()["display_text"]
        location = say("Mujhe income certificate chahiye")
        assert "Burari" not in location["display_text"] and "बुराड़ी" not in location["display_text"]
        say("Main Burari se hoon")
        payslip = say("Salary slip nahi hai")
        assert payslip["knowledge"]["status"] == "supported" and not payslip["changed_fields"]
        rule = say("Kya officer se attest karana hai?")
        card = page.locator(".voice-core .rule-sources")
        card.locator("summary").click()
        for citation in rule["knowledge"]["citations"]:
            source = card.get_by_role("link", name=citation["source_title"], exact=True)
            expect(source).to_have_attribute("href", citation["source_url"])
            expect(card.get_by_text(citation["section"], exact=True)).to_be_visible()
            expect(card.get_by_text(citation["excerpt"], exact=True)).to_be_visible()
        alternative = say("Kya mere client ka WhatsApp message proof chalega?")
        assert alternative["knowledge"]["status"] == "unverified"
        expect(page.locator(".voice-core h2")).to_contain_text("Yeh alternative verify nahi hua.")
        next_turn = say("Mera naam Asha Udaharan hai")
        assert next_turn["changed_fields"]["applicant_name"]["confirmed"]
        expect(page.locator(".turn-log .rule-sources summary")).to_have_count(3)
    finally:
        context.close()


def language_recovery_check(browser, url):
    """Resume an English guess, choose Hindi, then switch a partly completed draft to Tamil."""
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    uploads = []
    page.on("request", lambda r: uploads.append(r) if r.url.endswith("/v1/voice-turns") else None)
    page.goto(url)
    wait_turn = lambda r: r.url.endswith("/v1/voice-turns") and r.request.method == "POST"
    button = lambda label: page.get_by_role("button", name=label, exact=True)
    try:
        button("Try sample audio").click()
        page.get_by_label("Choose a sample").select_option("en-income")
        with page.expect_response(wait_turn) as detected:
            button("Use sample answer").click()
        result = detected.value.json()
        assert result["system_action"] == "confirm_language" and result["locale"] is None
        assert result["speech_meta"]["speech_locale"] == "en-IN"
        page.reload()
        expect(page.get_by_role("heading", name=result["display_text"], exact=True)).to_be_visible()
        choices = page.get_by_role("group", name="Choose your language")
        for label in ("हिन्दी", "English", "தமிழ்"):
            expect(choices.get_by_role("button", name=label, exact=True)).to_be_enabled()
        with page.expect_response(wait_turn) as selected:
            choices.get_by_role("button", name="हिन्दी", exact=True).click()
        hindi = selected.value.json()
        assert hindi["locale"] == "hi-IN" and hindi["speech_meta"]["speech_locale"] == "hi-IN"
        expect(page.get_by_role("heading", name=hindi["display_text"], exact=True)).to_be_visible()
        expect(page.locator(".turn-log").get_by_text("हिन्दी", exact=True)).to_have_attribute("translate", "no")
        expect(button("हाँ")).to_have_count(0)
        page.get_by_role("textbox", name="Your answer").fill("आय प्रमाण पत्र चाहिए")
        with page.expect_response(wait_turn) as confirmed:
            button("Send answer").click()
        assert confirmed.value.json()["changed_fields"]["service"]["confirmed"]
        with page.expect_response(wait_turn) as switched:
            page.get_by_role("combobox").select_option("ta-IN")
        tamil = switched.value.json()
        assert tamil["locale"] == "ta-IN" and tamil["speech_meta"]["speech_locale"] == "ta-IN"
        expect(page.get_by_role("heading", name=tamil["display_text"], exact=True)).to_be_visible()
        expect(page.locator("progress")).to_have_attribute("value", "1")
        expect(page.locator("html")).to_have_attribute("lang", "ta")
        assert len(uploads) == 4
        assert all(r.headers["content-type"].startswith("application/json") for r in uploads[1:])
    finally:
        secret = page.evaluate("sessionStorage.getItem('nagrik-session-v1')")
        if secret:
            ctx.request.delete(url + "/v1/sessions/current", headers={"Authorization": "Bearer " + secret},
                               data={"confirm": True})
        ctx.close()


def permission_checks(browser, url, real_config):
    """Check permission ordering with a simulated Sarvam configuration and a denied device."""
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    cfg = {**real_config, "external_audio": True, "stt_path": "sarvam/test"}
    cfg["locales"] = [{**loc, "stt_path": "sarvam/test"} for loc in cfg["locales"]]
    page.route("**/v1/voice-config", lambda route: route.fulfill(json=cfg))
    # Model the deterministic browser-denial path; count permission requests to verify ordering.
    page.add_init_script("""window.captureAttempts=0;
        Object.defineProperty(MediaDevices.prototype, 'getUserMedia', { value: () => {
          window.captureAttempts++; return Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
        }});""")
    page.goto(url)
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    mic = button("Hold to speak")
    expect(mic).to_be_enabled()
    mic.click()
    expect(page.get_by_role("dialog")).to_contain_text("Sarvam will receive your recording")
    assert page.evaluate("window.captureAttempts") == 0
    with page.expect_response(lambda r: r.url.endswith("/voice-consent")) as consent:
        button("Use text").click()
    assert consent.value.ok and consent.value.request.post_data_json == {"allow": False}
    expect(page.get_by_role("dialog")).to_have_count(0)
    mic.click()
    with page.expect_response(lambda r: r.url.endswith("/voice-consent")) as consent:
        button("Allow for this session").click()
    assert consent.value.ok and consent.value.request.post_data_json == {"allow": True}
    expect(page.get_by_role("dialog")).to_have_count(0)
    mic.click()
    expect(page.get_by_text("Microphone access is off.", exact=False)).to_be_visible()
    assert page.evaluate("window.captureAttempts") == 1

    button("Session help").click()
    with page.expect_response(lambda r: r.url.endswith("/voice-consent")):
        button("Turn off").click()
    # Automatic recognition and subsequently selected languages both require consent.
    button("Try sample audio").click()
    page.get_by_label("Choose a sample").select_option("en-income")
    with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns")) as guess:
        button("Use sample answer").click()
    assert guess.value.json()["locale"] is None
    mic.click()
    expect(page.get_by_role("dialog")).to_contain_text("Sarvam will receive your recording")
    assert page.evaluate("window.captureAttempts") == 1
    with page.expect_response(lambda r: r.url.endswith("/voice-consent")):
        button("Use text").click()
    with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns")) as selection:
        button("English").click()
    pinned = selection.value.json()
    assert pinned["locale"] == "en-IN"
    assert pinned["changed_fields"]["last_month_income_inr"]["value"] == 15_000
    expect(page.get_by_role("heading", name=pinned["display_text"], exact=True)).to_be_visible()
    mic.click()
    expect(page.get_by_role("dialog")).to_contain_text("Sarvam will receive your recording")
    assert page.evaluate("window.captureAttempts") == 1
    with page.expect_response(lambda r: r.url.endswith("/voice-consent")):
        button("Use text").click()
    button("Session help").click()
    button("Delete this session").click()
    button("Delete session").click()
    expect(page.get_by_role("heading", name="Session closed")).to_be_visible()
    ctx.close()


def main(url, report_path):
    evidence = {"host": platform.platform(), "viewport": "390x844", "checks": []}
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        expect.set_options(timeout=15000)
        silence = Path(work) / "silence.wav"
        with wave.open(str(silence), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(32_000))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"), headless=True,
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                  "--use-file-for-fake-audio-capture=" + str(silence)],
        )
        evidence["browser"] = browser.version
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, permissions=["microphone"])
        page = ctx.new_page()
        # Chromium's network inspector omits streaming multipart bodies. Inspect the actual
        # Blob header/digest at the fetch boundary without changing the request or response.
        page.add_init_script("""const originalFetch=window.fetch;
          window.fetch=function(input, init) {
            const blob=init?.body instanceof FormData && init.body.get('audio');
            if(blob){window.lastUpload=blob.arrayBuffer().then(async bytes=>{
              const data=new DataView(bytes);
              const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
              return {id:init.body.get('turn_id'), rate:data.getUint32(24,true), channels:data.getUint16(22,true),
                frames:data.getUint32(40,true)/data.getUint16(32,true),
                digest:Array.from(hash,x=>x.toString(16).padStart(2,'0')).join('')};
            });}
            return originalFetch.apply(this,arguments);
          };""")
        errors, turns = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: turns.append(req) if req.url.endswith("/v1/voice-turns") else None)
        page.goto(url)
        btn = page.get_by_role

        def button(label):
            return btn("button", name=label, exact=True)

        def watch_turn(act):
            with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns")) as pending:
                act()
            result = pending.value
            assert result.ok, (result.status, result.text())
            return result.json()

        def say(words, correct=False):
            page.get_by_role("textbox", name="Correction" if correct else "Your answer").fill(words)
            return watch_turn(button("Send answer").click)

        cfg = page.request.get(url + "/v1/voice-config").json()
        assert cfg["samples"]
        for item in [cfg, *cfg["locales"]]:
            for key in ("stt_path", "tts_path"):
                assert item[key] == "unavailable" or item[key].startswith("sarvam/"), (key, item[key])
        assert cfg["llm_path"] == "unavailable" or cfg["llm_path"].startswith("litellm/gemini-")
        evidence.update(stt=cfg["stt_path"], tts=cfg["tts_path"])
        expect(button("Review draft")).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        watch_turn(button("English").click)
        button("Review draft").click()
        expect(page.get_by_role("dialog")).to_be_visible()
        expect(page.get_by_text("Still needed", exact=True).first).to_be_visible()
        assert not button("Approve and create PDFs").count()
        button("Continue application").click()
        for answer in ("I need an income certificate", "I live in Burari", "My name is Asha Udaharan", "For a scholarship",
                       "House 7 Lane 2 Burari Delhi", "Myself", "Tailoring"):
            say(answer)
        button("Try sample audio").click()
        page.get_by_label("Choose a sample").select_option("en-income")
        expect(page.get_by_text(re.compile("These recordings are synthetic"))).to_be_visible()
        count = len(turns)
        button("Preview sample").click()
        expect(page.get_by_role("dialog").get_by_role("button", name="Stop", exact=True)).to_be_visible()
        assert len(turns) == count
        example = watch_turn(button("Use sample answer").click)
        assert example["changed_fields"]["last_month_income_inr"]["value"] == 15_000
        assert example["speech_meta"]["stt_path"] == "sample-replay"
        assert page.evaluate("window.lastUpload")["digest"] == next(c["sha256"] for c in cfg["samples"] if c["id"]=="en-income")
        evidence["checks"].append("Labelled sample preview makes zero turn requests; explicit use sends WAV.")

        # Interrupt the reply service once, *after* the new value commits.
        page.route("**/v1/voice-turns/*/audio", lambda route: route.abort(), times=1)
        amount = say("Last month I earned 18700 rupees")
        assert amount["changed_fields"]["last_month_income_inr"]["value"] == 18_700
        if amount["audio"]:
            expect(page.get_by_text("Your answer is saved.", exact=False)).to_be_visible()
            count = len(turns)
            with page.expect_response(lambda r: r.url.endswith("/audio") and r.ok):
                button("Replay").click()
            assert len(turns) == count
            evidence["checks"].append("Playback failure reports saved value; replay makes zero turn requests.")
        button("Make a correction").click()
        corrected = say("Not 18700, it was 16400", correct=True)
        assert corrected["changed_fields"]["last_month_income_inr"]["value"] == 16_400
        for answer in ("every month", "242000"):
            say(answer)
        summary = say("unknown")
        assert summary["system_action"] == "review" and summary["review"]["complete"]
        if summary["audio"]:
            expect(page.get_by_text("Speaking", exact=True).first).to_be_visible(timeout=60000)
        button("Review draft").click()
        dlg = page.get_by_role("dialog")
        expect(dlg.get_by_text("₹16,400", exact=False).first).to_be_visible()
        expect(dlg.get_by_text("₹2,42,000", exact=False).first).to_be_visible()
        if cfg["tts_path"] != "unavailable":
            # Resume the same authenticated review without another turn or field write.
            assert "16,400" in summary["display_text"] and "2,42,000" in summary["display_text"]
            stop = dlg.get_by_role("button", name="Stop playback", exact=True)
            if stop.count():
                stop.click()
            count = len(turns)
            with page.expect_response(lambda r: r.url.endswith("/audio") and r.ok):
                button("Listen to summary").click()
            assert len(turns) == count
            evidence["checks"].append("Full current summary and recovery playback used the same authenticated audio resource.")
        with page.expect_response(lambda r: r.url.endswith("/v1/approve"), timeout=90000) as accepted:
            button("Approve and create PDFs").click()
        assert accepted.value.ok
        for kind, label in (("filled_application", "Filled application"), ("demo_slip", "Demo acknowledgement")):
            with page.expect_download() as item:
                dlg.get_by_role("button", name=label, exact=True).click()
            data = item.value.path().read_bytes()
            assert data.startswith(b"%PDF-")
            text = " ".join(p.extract_text() or "" for p in PdfReader(BytesIO(data)).pages)
            if kind == "filled_application":
                compact = re.sub(r"[\s,]", "", text)
                for expected in [16400, 242000]:
                    assert re.search(r"(?<!\d)" + str(expected) + r"(?!\d)", compact)
                assert not re.search(r"(?<!\d)18700(?!\d)", compact)
            else:
                assert "government portal par submit nahi hua" in " ".join(text.split())
        evidence["checks"].append("Edited income 18,700 → 16,400; annual family income 2,42,000; both PDFs validated.")
        button("Close").click()

        if cfg["stt_path"] != "unavailable":
            before = page.locator("progress").get_attribute("value")
            mic = button("Hold to speak")
            mic.click()
            with page.expect_response(lambda r: r.url.endswith("/voice-consent") and r.ok):
                button("Allow for this session").click()
            mic.scroll_into_view_if_needed()
            bounds = mic.bounding_box()
            page.mouse.move(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
            with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns"), timeout=65000) as response:
                page.mouse.down()
                expect(mic).to_have_attribute("aria-pressed", "true")
                # Keep holding beyond the cap. The recorder must send the finished WAV once by itself.
            page.mouse.up()
            assert response.value.status == 422, response.value.text()
            header = page.evaluate("window.lastUpload")
            assert header["rate"] == 16000 and header["channels"] == 1
            duration = header["frames"] / header["rate"]
            assert 24.0 <= duration <= 25.0, duration
            assert page.locator("progress").get_attribute("value") == before
            evidence["checks"].append(f"Browser recorder ended virtual-mic capture at {duration:.3f}s; 16kHz mono WAV; silence 422; draft unaffected.")
            # Model consent being revoked on the server while a tab is still open.
            cloud = {**cfg, "external_audio": True, "stt_path": "sarvam/test"}
            cloud["locales"] = [{**loc, "stt_path": "sarvam/test"} for loc in cfg["locales"]]
            page.route("**/v1/voice-config", lambda route: route.fulfill(json=cloud))
            page.route("**/v1/voice-turns", lambda route: route.fulfill(status=403, json={
                "detail": "Permission is required before sending microphone audio to Sarvam.",
                "speech_meta": {"stt_path": "none", "llm_path": "none", "tts_path": "none"},
            }), times=1)
            mic.hover()
            page.mouse.down()
            expect(mic).to_have_attribute("aria-pressed", "true")
            with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns") and r.status == 403):
                page.mouse.up()
            upload = page.evaluate("window.lastUpload")
            count = len(turns)
            expect(page.get_by_role("dialog")).to_contain_text("Sarvam will receive your recording")
            with page.expect_response(lambda r: r.url.endswith("/voice-consent") and r.ok):
                button("Allow for this session").click()
            expect(button("Retry")).to_be_enabled()
            assert len(turns) == count
            with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns")):
                button("Retry").click()
            assert page.evaluate("window.lastUpload") == upload
            evidence["checks"].append("Simulated consent expiry required permission and an explicit retry of the original recording and turn ID.")
        button("Session help").click()
        button("Voice test results").click()
        with page.expect_download() as download:
            page.get_by_role("button", name=re.compile("Download results")).click()
        evidence["turns"] = json.loads(download.value.path().read_text())["results"]
        assert evidence["turns"] and all(r["os"] and r["browser"] and r["stt"] and r["tts"] for r in evidence["turns"])
        button("Close").click()
        button("Session help").click()
        button("Delete this session").click()
        button("Delete session").click()
        expect(page.get_by_role("heading", name="Session closed")).to_be_visible()
        assert not errors, errors
        evidence["checks"].append("Confirmed deletion closed the private session. No uncaught page errors.")
        ctx.close()
        official_sources_check(browser, url)
        evidence["checks"].append("Selected a service and area in Hindi, read cited guidance for three document questions, then resumed the application.")
        language_recovery_check(browser, url)
        evidence["checks"].append("Resumed an English detection, selected Hindi in one text turn, then switched the same partly completed draft to Tamil.")
        permission_checks(browser, url, cfg)
        evidence["checks"].append("Simulated Sarvam routing required prior consent for automatic and selected languages, including after revocation.")
        check_summary_playback(browser, url)
        evidence["checks"].append("Simulated blocked autoplay recovered on tap and kept the current saved review.")
        if report_path:
            Path(report_path).write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
        print(json.dumps({k: v for k, v in evidence.items() if k != "turns"}, ensure_ascii=False, indent=2), flush=True)
        # The Playwright context manager releases the browser and its driver together.


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--url", default="http://localhost:3000")
    cli.add_argument("--report")
    args = cli.parse_args()
    main(args.url.rstrip("/"), args.report)
