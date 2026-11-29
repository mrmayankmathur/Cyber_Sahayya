"""Speech selection and typed proposals. The only external calibration input is bundled synthetic speech."""
import base64
import binascii
import io
import json
import logging
import os
import re
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import httpx

from app import local_speech
from app.indian_numbers import amount_in_rupees

LOCALES = {"hi-IN": "हिन्दी", "ta-IN": "தமிழ்", "en-IN": "English"}
SAARAS = "saaras:v4"
BULBUL = {"hi-IN": ("bulbul:v3", "shubh"), "ta-IN": ("bulbul:v3", "shubh"), "en-IN": ("bulbul:v3", "shubh")}
GEMINI = "gemini-4-hydrogen"
verified_stt: set[str] = set()
verified_tts: set[str] = set()
verified_llm = False


class SpeechError(Exception):
    def __init__(self, detail: str = "", *, stt_path: str = "none"):
        super().__init__(detail)
        self.stt_path = stt_path


class SpeechUnavailable(SpeechError):
    pass


class UnclearSpeech(SpeechError):
    pass


class ConsentRequired(SpeechError):
    pass


@dataclass(frozen=True)
class Recognition:
    text: str
    locale: str | None
    path: str


def stt_path(locale: str | None) -> str:
    if os.getenv("SARVAM_API_KEY") and ((locale in verified_stt) if locale else len(verified_stt) == len(LOCALES)):
        return "sarvam/" + SAARAS
    return "whisper.cpp" if local_speech.local_stt_available() else "unavailable"


def tts_path(locale: str | None) -> str:
    locale = locale or "hi-IN"
    if os.getenv("SARVAM_API_KEY") and locale in verified_tts:
        return "sarvam/" + "/".join(BULBUL[locale])
    return "espeak-ng" if local_speech.local_tts_available(locale) else "unavailable"


def llm_path() -> str:
    return "litellm/" + GEMINI if verified_llm else "mock-proposal"


def _post(url, *, retry=False, **kwargs):
    """At most one retry on transient non-STT requests; never retry malformed input or authentication."""
    for attempt in range(2 if retry else 1):
        try:
            response = httpx.post(url, **kwargs)
            if attempt == 0 and retry and (response.status_code == 429 or response.status_code >= 500):
                time.sleep(0.15)
                continue
            response.raise_for_status()
            return response.json()
        except httpx.TransportError:
            if attempt or not retry:
                raise
            time.sleep(0.15)


def _sarvam_recognize(wav: bytes, locale: str | None) -> Recognition:
    reply = _post("https://api.sarvam.ai/speech-to-text",
                  headers={"api-subscription-key": os.environ["SARVAM_API_KEY"]},
                  data={"language_code": locale or "unknown", "model": SAARAS, "mode": "transcribe"},
                  files={"file": ("utterance.wav", wav, "audio/wav")}, timeout=25.0)
    text = reply["transcript"]
    if not isinstance(text, str) or not text.strip():
        raise UnclearSpeech(stt_path="sarvam/" + SAARAS)
    detected = local_speech.language_candidate(text, reply.get("language_code"), reply.get("language_probability"))
    return Recognition(text.strip(), detected, "sarvam/" + SAARAS)


def transcribe(audio: bytes, content_type: str, locale: str | None) -> Recognition:
    path = stt_path(locale)
    try:
        if path.startswith("sarvam/"):
            return _sarvam_recognize(local_speech.prepare_audio(audio, content_type), locale)
        if path == "whisper.cpp":
            text, detected = local_speech.transcribe_local(audio, content_type, locale)
            if not text.strip():
                raise UnclearSpeech(stt_path=path)
            return Recognition(text, detected, path)
    except local_speech.UnclearTranscript:
        raise UnclearSpeech(stt_path=path) from None
    except local_speech.NoSpeech:
        raise UnclearSpeech(stt_path="audio-validation") from None
    except (local_speech.LocalUnavailable, httpx.HTTPError, ValueError, TypeError, KeyError):
        pass
    raise SpeechUnavailable("Could not transcribe this recording. Record again, type, or choose a labelled sample.",
                            stt_path=path)


def _sarvam_speak(text, locale):
    model, speaker = BULBUL[locale]
    reply = _post("https://api.sarvam.ai/text-to-speech", retry=True,
                  headers={"api-subscription-key": os.environ["SARVAM_API_KEY"]},
                  json={"text": text, "language_code": locale, "model": model, "speaker": speaker,
                        "output_audio_codec": "wav"}, timeout=8.0)
    item = reply["audios"][0]
    encoded = item["audio"] if isinstance(item, dict) else item
    wav = base64.b64decode(encoded, validate=True)
    try:
        with wave.open(io.BytesIO(wav), "rb") as audio:
            valid = audio.getnframes() > 0 and audio.getnchannels() > 0 and audio.getframerate() > 0
    except (wave.Error, EOFError):
        valid = False
    if not valid:
        raise ValueError("Invalid Bulbul WAV")
    return wav


def _bulbul_review_audio(text: str, locale: str) -> bytes:
    if len(text) <= 2500:
        return _sarvam_speak(text, locale)
    # Long reviews must be heard in full. Bulbul limits each request to 2,500 characters.
    out = io.BytesIO()
    with wave.open(out, "wb") as combined:
        format_ = None
        while text:
            cut = len(text)
            if cut > 2500:
                space = text.rfind(" ", 0, 2501)
                cut = space if space > 0 else 2500
            clip = _sarvam_speak(text[:cut], locale)
            with wave.open(io.BytesIO(clip), "rb") as part:
                current = (part.getnchannels(), part.getsampwidth(), part.getframerate())
                if format_ is None:
                    format_ = current
                    combined.setparams((*current, 0, "NONE", "not compressed"))
                elif current != format_:
                    raise ValueError("Inconsistent Bulbul audio format")
                combined.writeframes(part.readframes(part.getnframes()))
            text = text[cut:].lstrip()
    return out.getvalue()


def synthesize(text: str, locale: str | None) -> str | None:
    locale = locale or "hi-IN"
    path = tts_path(locale)
    try:
        if path.startswith("sarvam/"):
            wav = _bulbul_review_audio(text, locale)
        elif path == "espeak-ng":
            wav = local_speech.synthesize_local(text, locale)
        else:
            return None
        return base64.b64encode(wav).decode("ascii")
    except (local_speech.LocalUnavailable, httpx.HTTPError, ValueError, TypeError, KeyError, IndexError,
            binascii.Error, wave.Error, EOFError):
        return None


def _gateway_proposal(text, context, locale):
    model = os.getenv("LITELLM_MODEL") or GEMINI
    base = os.environ["LITELLM_BASE_URL"].rstrip("/")
    key = os.getenv("LITELLM_API_KEY")
    key_file = os.getenv("NAGRIK_GATEWAY_KEY_FILE")
    if base == "http://litellm:4000/v1" and key_file:
        try:
            key = Path(key_file).read_text(encoding="ascii").strip()
        except OSError as exc:
            raise ValueError("Bundled gateway token is unavailable") from exc
    instructions = (
        'Extract only an explicit answer to the current question. Return a JSON object with '
        'intent="propose_field", field (the pending field ID), value (string or integer), and '
        'evidence (a verbatim span from the utterance). Return {} for unrelated or uncertain input. '
        'Never emit confirmations, approval decisions, commands or a response to the citizen.'
    )
    question = {"field": context.get("field"), "question": context.get("previous_question"),
                "locale": locale, "utterance": text}
    result = _post(base + "/chat/completions", retry=True,
                   headers={"Authorization": f"Bearer {key}"} if key else {},
                   json={"model": model, "response_format": {"type": "json_object"},
                         "messages": [{"role": "system", "content": instructions},
                                      {"role": "user", "content": json.dumps(question, ensure_ascii=False)}]},
                   timeout=6.0)
    if not isinstance(result, dict):
        raise TypeError("Expected the gateway response to be a JSON object")
    return result.get("model", ""), json.loads(result["choices"][0]["message"]["content"])


def propose(text: str, context: dict, locale: str | None) -> object | None:
    if verified_llm:
        try:
            _, parsed = _gateway_proposal(text, context, locale)
            return parsed
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            return None
    # A keyless example of a grounded model proposal. The normal confirmation rules still apply.
    if context.get("field") == "applicant_name":
        match = re.fullmatch(r"please (?:write|enter) (.+?) on (?:the|my) form[.!]?", text, re.IGNORECASE)
        if match:
            value = match.group(1)
            return {"intent": "propose_field", "field": "applicant_name", "value": value, "evidence": value}
    return None


def verify_configured_models() -> dict:
    """Use real synthetic requests before selecting a configured cloud path for citizen traffic."""
    global verified_llm
    verified_stt.clear()
    verified_tts.clear()
    verified_llm = False
    if os.getenv("SARVAM_API_KEY"):
        for locale in LOCALES:
            clip = next((s for s in local_speech.samples() if s["locale"] == locale), None)
            if clip:
                try:
                    result = _sarvam_recognize(local_speech.sample_bytes(clip["id"]), None)
                    expected = amount_in_rupees(clip["transcript"])
                    if result.locale == locale and (result.text == clip["transcript"] or
                            expected is not None and amount_in_rupees(result.text) == expected):
                        verified_stt.add(locale)
                except (httpx.HTTPError, ValueError, KeyError, TypeError, UnclearSpeech):
                    pass
            try:
                _sarvam_speak({"hi-IN": "परीक्षण के लिए नमस्ते।", "ta-IN": "வணக்கம்.", "en-IN": "Hello."}[locale], locale)
                verified_tts.add(locale)
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                pass
    if os.getenv("LITELLM_BASE_URL"):
        try:
            utterance = "Please write Asha on the form"
            reported, value = _gateway_proposal(utterance, {"field": "applicant_name"}, "en-IN")
            evidence = value.get("evidence") if isinstance(value, dict) else None
            verified_llm = (isinstance(reported, str) and reported.split("/")[-1] == GEMINI
                            and isinstance(value, dict) and value.get("intent") == "propose_field"
                            and value.get("field") == "applicant_name" and value.get("value") == "Asha"
                            and isinstance(evidence, str) and "Asha" in evidence and evidence in utterance)
            if not verified_llm:
                logging.getLogger(__name__).warning("Gemini startup probe returned an unexpected model or field proposal.")
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError) as exc:
            reason = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
            logging.getLogger(__name__).warning("Gemini startup probe failed (%s). Using local proposals.", reason)
    return {"saaras": sorted(verified_stt), "bulbul": sorted(verified_tts), "gemini": verified_llm}


def voice_config() -> dict:
    locales = [{"code": loc, "label": label, "stt_path": stt_path(loc), "tts_path": tts_path(loc)}
               for loc, label in LOCALES.items()]
    return {"external_audio": any(loc["stt_path"].startswith("sarvam/") for loc in locales),
            "stt_path": stt_path(None), "tts_path": tts_path(None), "llm_path": llm_path(),
            "locales": locales, "samples": [
                {**s, "url": "/v1/voice-samples/" + s["id"]} for s in local_speech.samples()
            ]}
