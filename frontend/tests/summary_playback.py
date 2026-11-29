"""Exercise a browser's user-gesture requirement with an authenticated review and a test WAV."""

import io
import json
import wave
from uuid import uuid4

from playwright.sync_api import expect


def check_summary_playback(browser, url):
    context = browser.new_context(base_url=url)
    created = context.request.post("/v1/sessions")
    assert created.ok
    session = created.json()
    headers = {"Authorization": "Bearer " + session["secret"]}
    try:
        selected = context.request.post("/v1/voice-turns", headers=headers, data={
            "turn_id": str(uuid4()), "expected_revision": session["revision"], "text": "English",
        })
        assert selected.ok and selected.json()["locale"] == "en-IN"
        page = context.new_page()
        page.add_init_script("if (location.origin === new URL(" + json.dumps(url) + ").origin) "
                             "sessionStorage.setItem('nagrik-session-v1'," + json.dumps(session["secret"]) + ");")
        page.add_init_script("""{
          const play = HTMLMediaElement.prototype.play;
          window.summaryPlayed = false;
          let first = true;
          HTMLMediaElement.prototype.play = function(...args) {
            if (first) { first = false; return Promise.reject(new DOMException("Tap to play", "NotAllowedError")); }
            this.addEventListener("playing", () => { window.summaryPlayed = true; }, {once: true});
            return play.apply(this, args);
          };
        }""")
        wav = io.BytesIO()
        with wave.open(wav, "wb") as recording:
            recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            recording.writeframes(bytes(16000))
        review_turns, audio_reads = [], []

        def review(route):
            response = route.fetch()
            result = response.json()
            assert response.ok and result["system_action"] == "review"
            turn_id = route.request.post_data_json["turn_id"]
            review_turns.append(turn_id)
            result["audio"] = {"url": f"/v1/voice-turns/{turn_id}/audio", "media_type": "audio/wav"}
            route.fulfill(json=result)

        def voice(route):
            assert route.request.header_value("Authorization") == headers["Authorization"]
            audio_reads.append(route.request.url)
            route.fulfill(content_type="audio/wav", body=wav.getvalue())

        page.route("**/v1/voice-turns", review)
        page.route("**/v1/voice-turns/*/audio", voice)
        page.goto(url)
        page.get_by_role("button", name="Review draft", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_text("Your summary is ready.", exact=False)).to_be_visible(timeout=20000)
        dialog.get_by_role("button", name="Listen to summary", exact=True).click()
        page.wait_for_function("window.summaryPlayed")
        assert len(review_turns) == len(audio_reads) == 1
    finally:
        try:
            assert context.request.delete("/v1/sessions/current", headers=headers, data={"confirm": True}).ok
        finally:
            context.close()
