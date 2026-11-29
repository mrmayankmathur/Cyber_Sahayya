import io
import random
import shutil
import wave

import pytest

from app import local_speech as speech, providers


def pcm_wav(samples):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(samples)
    return data.getvalue()


def test_synthetic_audio_requires_explicit_id_and_matching_content():
    entries = speech.samples()
    assert {entry["locale"] for entry in entries} == {"hi-IN", "ta-IN", "en-IN"}
    for entry in entries:
        assert entry["synthesized_by"] == "sarvam/bulbul:v3/shubh"
        data = speech.sample_bytes(entry["id"])
        assert speech.transcribe_sample(entry["id"], data) == (entry["transcript"], entry["locale"])
        with pytest.raises(ValueError):
            speech.transcribe_sample(entry["id"], data + b"altered")
    with pytest.raises(ValueError):
        speech.transcribe_sample("", speech.sample_bytes(entries[0]["id"]))
    with pytest.raises(ValueError):
        speech.sample_bytes("../manifest")


def test_empty_quiet_and_overlong_recordings():
    for samples in (b"", bytes(16000 * 2), bytes(16000 * 2 * 25 + 2)):
        with pytest.raises(speech.NoSpeech):
            speech.prepare_audio(pcm_wav(samples), "audio/wav")


def test_noise_rejected_by_bundled_voice_activity_detector():
    noise = random.Random(17).randbytes(16000 * 2 * 2)
    with pytest.raises(speech.NoSpeech):
        speech.prepare_audio(pcm_wav(noise), "audio/wav")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="22.05 kHz samples require the production audio decoder")
@pytest.mark.parametrize("sample_id", ["hi-income", "ta-income", "en-income"])
def test_activity_detector_accepts_speech_in_each_offered_language(sample_id):
    wav = speech.prepare_audio(speech.sample_bytes(sample_id), "audio/wav")
    with wave.open(io.BytesIO(wav)) as audio:
        assert audio.getframerate() == 16000 and audio.getnframes() > 0


def test_missing_credentials_offer_text_and_labelled_examples_without_speech_or_model(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_BASE_URL", raising=False)
    monkeypatch.setattr(providers, "_post", lambda *_args, **_kwargs: pytest.fail("Unexpected external call"))
    assert providers.verify_configured_models() == {
        "saaras": [], "automatic_saaras": False, "bulbul": [], "gemini": False,
    }
    config = providers.voice_config()
    assert config["external_audio"] is False
    assert config["stt_path"] == config["tts_path"] == config["llm_path"] == "unavailable"
    for item in config["locales"]:
        assert item["stt_path"] == item["tts_path"] == "unavailable"
    with pytest.raises(providers.SpeechUnavailable):
        providers.transcribe(b"unknown recording", "audio/wav", "hi-IN")
    assert providers.synthesize("परीक्षण", "hi-IN") is None
    assert providers.propose("please enter Asha on the form", {"field": "applicant_name"}, "en-IN") is None


def test_verified_automatic_and_pinned_saaras_routes_are_independent(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "fixture-only")
    monkeypatch.setattr(providers, "verified_stt", {"unknown", "hi-IN"})
    monkeypatch.setattr(providers, "verified_tts", {"hi-IN"})
    assert providers.stt_path(None) == providers.stt_path("hi-IN") == "sarvam/saaras:v4"
    assert providers.stt_path("ta-IN") == providers.tts_path("ta-IN") == "unavailable"
    assert providers.tts_path("hi-IN") == "sarvam/bulbul:v3/shubh"


def test_gateway_abstains_if_the_model_response_changes(monkeypatch):
    monkeypatch.setattr(providers, "verified_llm", True)
    monkeypatch.setenv("LITELLM_BASE_URL", "https://gateway.example/v1")
    monkeypatch.setattr(providers, "_post", lambda *args, **kwargs: {
        "model": "different-model", "choices": [{"message": {"content": "{\"value\":\"Asha\"}"}}],
    })
    assert providers.propose("Please enter Asha on the form", {"field": "applicant_name"}, "en-IN") is None


def test_gateway_rejects_non_gemini_configuration_before_any_request(monkeypatch):
    monkeypatch.setenv("LITELLM_MODEL", "different-provider/different-model")
    monkeypatch.setattr(providers, "_post", lambda *_args, **_kwargs: pytest.fail("Unexpected provider call"))
    with pytest.raises(ValueError, match="Gemini model ID"):
        providers._gateway_proposal("Synthetic utterance", {}, "en-IN")


@pytest.mark.parametrize("hint,reported,probability,text,candidate", [
    (None, "en-IN", 0.38, "Hindi", None),
    (None, "en-IN", 0.95, "தமிழில் பேசவும்", None),
    (None, "hi-IN", 0.83, "मेरी salary कितनी है", "hi-IN"),
    ("hi-IN", "hi-IN", None, "कमाई ₹12,000 थी", "hi-IN"),
])
def test_saaras_submits_one_transcription_and_preserves_source_words(
        monkeypatch, hint, reported, probability, text, candidate):
    calls = []
    monkeypatch.setenv("SARVAM_API_KEY", "fixture-only")
    monkeypatch.setattr(providers, "stt_path", lambda _: "sarvam/" + providers.SAARAS)
    monkeypatch.setattr(speech, "prepare_audio", lambda *_: b"test WAV")

    def request(url, **kwargs):
        calls.append((url, kwargs))
        return {"transcript": text, "language_code": reported, "language_probability": probability}

    monkeypatch.setattr(providers, "_post", request)
    result = providers.transcribe(b"microphone", "audio/wav", hint)
    assert result.text == text and result.locale == candidate
    [(url, request)] = calls
    assert url == "https://api.sarvam.ai/speech-to-text"
    assert request["data"] == {"model": providers.SAARAS, "mode": "transcribe", "language_code": hint or "unknown"}
    assert not request.get("retry")
