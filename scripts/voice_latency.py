"""Measure real browser press / release → first reply playback using a synthetic WAV."""
import argparse
import base64
import hashlib
import json
import os
import platform
import sys
import uuid
import wave
from array import array
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright


# Only the input device is replaced. The recorder worklet, multipart request, session,
# real STT, parser, synthesizer, audio download, and HTMLAudioElement are the app's.
INSTRUMENT = """
(() => {
  const b = window.voiceBenchmark = {};
  b.contexts = [];
  const NativeContext = window.AudioContext;
  window.AudioContext = class extends NativeContext {
    constructor(options={}) { super({...options, sinkId:{type:"none"}}); b.contexts.push(this); }
  };
  navigator.mediaDevices.getUserMedia = async () => {
    b.deviceRequested = true;
    const ctx = new AudioContext();
    await ctx.resume();
    const destination = ctx.createMediaStreamDestination();
    const idle = ctx.createConstantSource();
    idle.offset.value = 0;
    idle.connect(destination);
    idle.start();
    b.feed = async encoded => {
      const wav = Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0));
      const buffer = await ctx.decodeAudioData(wav.buffer);
      const player = ctx.createBufferSource();
      player.buffer = buffer;
      player.connect(destination);
      await new Promise((done, reject) => {
        const timer = setTimeout(() => reject(Error("Synthetic input clock stalled")), 32000);
        player.onended = () => { clearTimeout(timer); b.inputEnded = performance.now(); done(); };
        player.start();
      });
    };
    return destination.stream;
  };
  window.addEventListener('pointerup', e => {
    if (e.target.closest('.record-button')) b.released = performance.now();
  }, true);
  const nativePlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function(...args) {
    this.addEventListener('playing', () => {
      if (b.released && !b.playing) b.playing = performance.now();
    }, {once:true});
    return nativePlay.apply(this, args);
  };
})();
"""

LANGUAGES = {"hi-IN": "Hindi", "ta-IN": "Tamil", "en-IN": "English"}
FIELDS = {"amount": "last_month_income_inr", "name": "applicant_name"}


def clip_tail(path):
    """Quiet WAV tail, measured to the last 10ms RMS window above -45 dBFS."""
    with wave.open(str(path)) as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError("Use a mono 16-bit PCM WAV.")
        rate = wav.getframerate()
        if not 0 < wav.getnframes() <= 25 * rate:
            raise ValueError("Use a nonempty synthetic WAV of 25 seconds or less.")
        samples = array("h", wav.readframes(wav.getnframes()))
    if sys.byteorder != "little":
        samples.byteswap()
    window = max(1, rate // 100)
    for end in range(len(samples), 0, -window):
        group = samples[max(end-window, 0):end]
        if sum(s*s for s in group) / len(group) > (32768 * 10 ** (-45/20)) ** 2:
            return round(1000 * (len(samples) - end) / rate)
    return None


def post(path, data, request, token=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    response = request.post(path, data=data, headers=headers, timeout=90000)
    if not response.ok:
        raise RuntimeError(f"Setup endpoint {path} returned HTTP {response.status}.")
    return response.json()


def measure(page, field, expected, encoded, tail, row):
    page.evaluate("() => { const b=window.voiceBenchmark; b.released=b.playing=b.inputEnded=0; }")
    mic = page.locator(".record-button:enabled")
    mic.wait_for()
    mic.hover()
    page.mouse.down()
    page.wait_for_selector('.record-button[aria-pressed="true"]', timeout=12000)
    with page.expect_response(lambda r: r.url.endswith("/v1/voice-turns") and r.request.method == "POST",
                              timeout=90000) as future:
        page.evaluate("(encoded) => window.voiceBenchmark.feed(encoded)", encoded)
        page.mouse.up()

    response = future.value
    row["http"] = response.status
    if not response.ok:
        rejection = response.json()
        row["error"] = rejection.get("detail", "turn rejected")
        row.update(rejection.get("speech_meta", {}))
        return
    result = response.json()
    saved = result["changed_fields"].get(FIELDS[field], {})
    actual = saved.get("value")
    row.update(result["speech_meta"], transcript=result["transcript"], tts_text=result["tts_text"],
               actual=actual, confirmed=saved.get("confirmed"), revision=result["revision"],
               correct=(str(actual) == expected), action=result["system_action"])
    if result.get("audio"):
        page.wait_for_function("window.voiceBenchmark.playing > 0", timeout=35000)
        timing = page.evaluate("""() => {
            const {playing,released,inputEnded} = window.voiceBenchmark;
            return [Math.round(playing-released), Math.round(playing-inputEnded)];
        }""")
        row["release_to_first_playing_ms"] = timing[0]
        row["estimated_speech_end_to_first_playing_ms"] = timing[1] + tail if tail is not None else None
    else:
        row["error"] = "No audio link returned."


def run_trial(browser, args, encoded, tail, metadata):
    context = browser.new_context(base_url=args.url)
    row = dict(metadata, at=datetime.now(timezone.utc).isoformat())
    token = None
    page = None
    try:
        request = context.request
        config = request.get("/v1/voice-config").json()
        configured = next(item for item in config["locales"] if item["code"] == args.locale)
        row["configured_paths"] = {k: configured[k] for k in ("stt_path", "tts_path")}
        row["configured_paths"]["llm_path"] = config["llm_path"]
        creation = post("/v1/sessions", {}, request)
        token, revision = creation["secret"], creation["revision"]
        if config["external_audio"]:
            if not args.external_synthetic:
                raise ValueError("External STT is active. Use --external-synthetic to consent to sending this synthetic clip.")
            post("/v1/sessions/current/voice-consent", {"allow": True}, request, token)
        prepare = [LANGUAGES[args.locale], "change my " + args.field]
        if args.prior and not args.prior_wav:
            prepare.append(args.prior)
        for text in prepare:
            result = post("/v1/voice-turns", {"text": text, "expected_revision": revision,
                          "turn_id": str(uuid.uuid4())}, request, token)
            revision = result["revision"]

        context.add_init_script("if (location.origin === new URL(" + json.dumps(args.url)
                                + ").origin) sessionStorage.setItem('nagrik-session-v1'," + json.dumps(token) + ");")
        context.add_init_script(INSTRUMENT)
        page = context.new_page()
        logs = []
        def response_info(response):
            if response.url.endswith("/audio") and response.ok:
                actual_tts = response.header_value("x-tts-path")
                if actual_tts:
                    row["playback_tts_path"] = actual_tts
            elif response.status >= 400:
                logs.append(f"{response.status} {response.url.split('?')[0]}")

        page.on("pageerror", lambda error: logs.append(str(error)))
        page.on("requestfailed", lambda req: logs.append(req.url.split("?")[0] + " " + str(req.failure)))
        page.on("response", response_info)
        page.goto(args.url, wait_until="domcontentloaded")
        if args.prior_wav:
            prior = args.prior_wav.read_bytes()
            first = dict(metadata, expected=args.prior, clip_sha256=hashlib.sha256(prior).hexdigest(),
                         clip_quiet_tail_ms=clip_tail(args.prior_wav))
            measure(page, args.field, args.prior, base64.b64encode(prior).decode("ascii"),
                    first["clip_quiet_tail_ms"], first)
            first["playback_tts_path"] = row.pop("playback_tts_path", None)
            row["prior_recording"] = first
        measure(page, args.field, args.expected, encoded, tail, row)
        if args.prior_wav:
            row["pair_correct"] = bool(first.get("correct") and row.get("correct") and row.get("action") == "corrected")
    except Exception as exc:
        row["error"] = str(exc).split("Call log:")[0].strip()
        if page:
            row["ui_status"] = page.locator("[role=status]").all_text_contents()
            row["browser_errors"] = logs
            row["capture_diagnostic"] = page.evaluate("""() => ({
                deviceRequested: !!window.voiceBenchmark?.deviceRequested,
                feedReady: typeof window.voiceBenchmark?.feed,
                states: window.voiceBenchmark?.contexts.map(ctx => [ctx.state,ctx.currentTime]),
                active: navigator.userActivation.hasBeenActive
            })""")
    finally:
        if token:
            try:
                deleted = context.request.delete("/v1/sessions/current", data={"confirm": True},
                                                 headers={"Authorization": "Bearer " + token}, timeout=15000)
                row["purged"] = deleted.status == 204
            except Exception:
                row["purged"] = False
        context.close()
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--wav", type=Path, required=True, help="Known synthetic mono PCM16 WAV, at most 25 seconds")
    parser.add_argument("--locale", choices=LANGUAGES, required=True)
    parser.add_argument("--field", choices=FIELDS, required=True)
    parser.add_argument("--expected", required=True, help="Expected transcription-derived field value")
    parser.add_argument("--prior", help="Initial text value for testing corrections")
    parser.add_argument("--prior-wav", type=Path, help="Record the prior spoken amount in the same session (requires --prior).")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True, help="One JSON record per independent session")
    parser.add_argument("--chrome", default=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
    parser.add_argument("--external-synthetic", action="store_true", help="Permit cloud STT for this synthetic WAV")
    args = parser.parse_args()
    if args.prior_wav and not args.prior:
        parser.error("--prior-wav requires --prior to check the first recording.")
    wav = args.wav.read_bytes()
    encoded = base64.b64encode(wav).decode("ascii")
    tail = clip_tail(args.wav)
    metadata = {"locale": args.locale, "expected": args.expected, "field": args.field,
                "source": "synthetic WAV through a browser MediaStream", "clip_sha256": hashlib.sha256(wav).hexdigest(),
                "clip_quiet_tail_ms": tail, "os": platform.platform(), "release_to_first_playing_ms": None,
                "estimated_speech_end_to_first_playing_ms": None, "stt_path": None, "tts_path": None, "llm_path": None}
    with sync_playwright() as pw, args.out.open("w", encoding="utf8") as report:
        browser = pw.chromium.launch(executable_path=args.chrome, args=["--autoplay-policy=no-user-gesture-required",
                                     "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                     "--disable-audio-output"])
        browser_name = "Google Chrome" if args.chrome and "Google Chrome" in args.chrome else "Chromium"
        metadata["browser"] = browser_name + " " + browser.version
        for index in range(1, args.attempts + 1):
            row = run_trial(browser, args, encoded, tail, metadata)
            line = json.dumps(dict(attempt=index, **row), ensure_ascii=False)
            print(line, file=report, flush=True)
            print(line, flush=True)
        # Each trial already closes its context. The Playwright context manager
        # stops the driver and its browser when the report has been flushed.


if __name__ == "__main__":
    main()
