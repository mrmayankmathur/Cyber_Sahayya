import io
import json
import random
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app import local_speech as speech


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
    if not shutil.which("vad-speech-segments") or not speech._model(speech.VAD_MODEL).is_file():
        pytest.skip("requires the offline Docker speech image")
    noise = random.Random(17).randbytes(16000 * 2 * 2)
    with pytest.raises(speech.NoSpeech):
        speech.prepare_audio(pcm_wav(noise), "audio/wav")


@pytest.mark.parametrize("locale,utterance", [
    ("hi-IN", "साढ़े छह हज़ार रुपये।"),
    ("en-IN", "Six thousand five hundred rupees."),
    ("ta-IN", "ஆறாயிரத்து ஐந்நூறு ரூபாய்."),
])
def test_local_dynamic_reply_is_a_playable_wave(locale, utterance):
    if not speech.local_tts_available(locale):
        pytest.skip("requires eSpeak NG")
    with wave.open(io.BytesIO(speech.synthesize_local(utterance, locale))) as audio:
        assert audio.getnframes() > audio.getframerate() // 4
        assert any(audio.readframes(audio.getnframes()))


@pytest.mark.parametrize("hint,reported,score,transcript,candidate", [
    (None, "en", 0.36, "Hindi", None),
    (None, "en", 0.93, "मेरी आय पंद्रह हज़ार है", None),
    (None, "ta", 0.61, "எனது வருமானம்", "ta-IN"),
    ("hi-IN", "hi", None, "मेरी salary दस हज़ार है", "hi-IN"),
])
def test_whisper_language_evidence_uses_a_single_original_language_decode(
        monkeypatch, tmp_path, hint, reported, score, transcript, candidate):
    model = tmp_path / speech.STT_MODEL
    model.touch()
    monkeypatch.setattr(speech, "_model", lambda _: model)
    monkeypatch.setattr(speech.shutil, "which", lambda executable: executable)
    monkeypatch.setattr(speech, "prepare_audio", lambda *_: pcm_wav(bytes(32000)))
    invocations = []

    def run(args, **kwargs):
        invocations.append(args)
        data = {"result": {"language": reported}, "params": {"translate": False},
                "model": {"multilingual": True}, "transcription": [{"text": transcript}]}
        Path(args[args.index("-of") + 1]).with_suffix(".json").write_text(json.dumps(data))
        diagnostic = f"whisper_full_with_state: auto-detected language: {reported} (p = {score})\n"
        return subprocess.CompletedProcess(args, 0, stderr=diagnostic.encode() if score is not None else None)

    monkeypatch.setattr(speech.subprocess, "run", run)
    assert speech.transcribe_local(b"microphone", "audio/wav", hint) == (transcript, candidate)
    [invocation] = invocations
    assert invocation[invocation.index("-l") + 1] == (hint.split("-")[0] if hint else "auto")
    assert "-tr" not in invocation and "--translate" not in invocation


@pytest.mark.parametrize("hint,reported,probability,text,candidate", [
    (None, "en-IN", 0.38, "Hindi", None),
    (None, "en-IN", 0.95, "தமிழில் பேசவும்", None),
    (None, "hi-IN", 0.83, "मेरी salary कितनी है", "hi-IN"),
    ("hi-IN", "hi-IN", None, "कमाई ₹12,000 थी", "hi-IN"),
])
def test_saaras_submits_one_transcription_and_preserves_source_words(
        monkeypatch, hint, reported, probability, text, candidate):
    from app import providers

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
