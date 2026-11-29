"""Private CPU speech and content-addressed synthetic examples."""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path


SAMPLE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "speech"
VOICES = {"hi-IN": "hi", "ta-IN": "ta", "en-IN": "en"}
PCM_RATE = 16000
MAX_SECONDS = 25
STT_MODEL = "ggml-small-q5_1.bin"
VAD_MODEL = "ggml-silero-v5.1.2.bin"


class NoSpeech(ValueError):
    """The recording did not contain a usable spoken answer."""


class UnclearTranscript(NoSpeech):
    """The recognizer ran but returned no usable words."""


class LocalUnavailable(RuntimeError):
    """The requested local speech tools or model are unavailable."""


def _model(name: str) -> Path:
    return Path(os.environ.get("NAGRIK_MODEL_DIR", "/opt/nagrik/models")) / name


def local_stt_available() -> bool:
    return all((
        shutil.which("whisper-cli"), shutil.which("vad-speech-segments"), shutil.which("ffmpeg"),
        _model(STT_MODEL).is_file(), _model(VAD_MODEL).is_file(),
    ))


def local_tts_available(locale: str | None = None) -> bool:
    return bool(shutil.which("espeak-ng")) and (locale is None or locale in VOICES)


@lru_cache(maxsize=1)
def _catalogue() -> dict[str, dict]:
    entries = json.loads((SAMPLE_DIR / "manifest.json").read_text(encoding="utf8"))
    return {item["id"]: item for item in entries}


def samples() -> list[dict]:
    return [dict(entry) for entry in _catalogue().values()]


def sample_bytes(sample_id: str) -> bytes:
    entry = _catalogue().get(sample_id)
    if entry is None:
        raise ValueError("Unknown synthetic sample")
    data = (SAMPLE_DIR / (entry["id"] + ".wav")).read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise LocalUnavailable("Bundled speech sample failed checksum verification")
    return data


def transcribe_sample(sample_id: str, audio: bytes) -> tuple[str, str]:
    entry = _catalogue().get(sample_id)
    if entry is None or hashlib.sha256(audio).hexdigest() != entry["sha256"]:
        raise ValueError("The recording does not match the selected synthetic sample")
    return entry["transcript"], entry["locale"]


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setparams((1, 2, PCM_RATE, 0, "NONE", "not compressed"))
        writer.writeframes(pcm)
    return buf.getvalue()


def _decode_pcm(audio: bytes) -> bytes:
    max_frames = PCM_RATE * MAX_SECONDS
    try:
        with wave.open(io.BytesIO(audio)) as reader:
            if (reader.getframerate(), reader.getnchannels(), reader.getsampwidth()) == (PCM_RATE, 1, 2):
                return reader.readframes(max_frames + 1)
    except (wave.Error, EOFError):
        pass

    executable = shutil.which("ffmpeg")
    if not executable:
        raise LocalUnavailable("Install FFmpeg to decode microphone recordings")
    # Only accept bytes from stdin. Limit the decoded duration even for highly compressed input.
    data = subprocess.run(
        [executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "pipe",
         "-i", "pipe:0", "-vn", "-map", "0:a:0", "-ac", "1", "-ar", str(PCM_RATE),
         "-t", str(MAX_SECONDS + 1), "-f", "s16le", "pipe:1"],
        input=audio, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12,
    )
    if data.returncode:
        raise NoSpeech("The recording could not be decoded. Please record the same answer again.")
    return data.stdout


def prepare_audio(audio: bytes, content_type: str) -> bytes:
    """Decode, enforce the recording limit and run VAD without calling a transcription service."""
    try:
        pcm = _decode_pcm(audio)
    except subprocess.TimeoutExpired:
        raise NoSpeech("The recording could not be decoded. Please try again.") from None
    if len(pcm) > MAX_SECONDS * PCM_RATE * 2:
        raise NoSpeech("Record one answer in 25 seconds or less.")
    if len(pcm) < PCM_RATE // 4 * 2 or not any(pcm):
        raise NoSpeech("No clear speech. Please say the same answer again.")
    detector = shutil.which("vad-speech-segments")
    model = _model(VAD_MODEL)
    if not detector or not model.is_file():
        raise LocalUnavailable("The speech detector is unavailable")
    wav = _wav(pcm)
    with tempfile.TemporaryDirectory(prefix="nagrik-vad-") as work:
        source = Path(work) / "input.wav"
        source.write_bytes(wav)
        try:
            result = subprocess.run(
                [detector, "-np", "-vm", str(model), "-t", "2", "-f", str(source)],
                capture_output=True, timeout=12,
            )
        except subprocess.TimeoutExpired:
            raise LocalUnavailable("Speech detection timed out") from None
    if result.returncode:
        raise LocalUnavailable("Speech detection could not run")
    if not re.search(rb"Detected [1-9]\d* speech segments", result.stdout):
        raise NoSpeech("No clear speech. Please say the same answer again.")
    return wav


def language_candidate(text: str, language: object, probability: object = None) -> str | None:
    """Keep the transcript, but withhold a language suggestion when the evidence conflicts."""
    if not isinstance(language, str):
        return None
    # For detectors that report a score, the candidate must outweigh all alternatives combined.
    if probability is not None and (type(probability) not in (int, float) or not 0.5 < probability <= 1):
        return None
    if language == "en-IN":
        letters = [letter for letter in text if letter.isalpha()]
        if letters and all("\u0900" <= c <= "\u097f" or "\u0b80" <= c <= "\u0bff" for c in letters):
            return None
    return language


def transcribe_local(audio: bytes, content_type: str, locale: str | None) -> tuple[str, str | None]:
    executable = shutil.which("whisper-cli")
    if not executable or not _model(STT_MODEL).is_file():
        raise LocalUnavailable("Local microphone transcription is unavailable")
    normalized = prepare_audio(audio, content_type)
    # The Whisper encoder consumes one frame per 20 ms. Shortening Hindi/auto
    # context lost amounts in the Linux tests. Keep the full window for those.
    with wave.open(io.BytesIO(normalized)) as utterance:
        frames_with_padding = (utterance.getnframes() + 319) // 320 + 100
    encoder_frames = min(1500, max(768, frames_with_padding)) if locale in {"ta-IN", "en-IN"} else 1500
    with tempfile.TemporaryDirectory(prefix="nagrik-stt-") as work:
        source = Path(work) / "input.wav"
        output = Path(work) / "recognized"
        source.write_bytes(normalized)
        try:
            run = subprocess.run(
                [executable, "-ng", "-nf", "-t", "4", "-bs", "1", "-bo", "1", "-ac", str(encoder_frames),
                 "-l", locale.split("-")[0] if locale else "auto",
                 "-m", str(_model(STT_MODEL)), "-f", str(source), "-oj", "-of", str(output)],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE if locale is None else subprocess.DEVNULL, timeout=60,
            )
            if run.returncode:
                raise LocalUnavailable("The local speech recognizer failed")
            result = json.loads(output.with_suffix(".json").read_text(encoding="utf8"))
            if result["params"]["translate"] is not False or result["model"]["multilingual"] is not True:
                raise LocalUnavailable("Expected original-language transcription from the multilingual model")
            text = " ".join(part["text"].strip() for part in result["transcription"]).strip()
            language = result["result"]["language"]
            if not isinstance(language, str):
                raise ValueError("The recognizer omitted its language code")
        except (subprocess.TimeoutExpired, OSError, KeyError, TypeError, ValueError):
            raise LocalUnavailable("The local speech recognizer could not return a transcript") from None
    if (not any(letter.isalnum() for letter in text)
            or re.fullmatch(r"[\[(].*[\])]", text)
            or re.search(r"(\S{1,4})\1{5,}", text)):
        raise UnclearTranscript("The words were unclear. Please say the same answer again.")
    probability = None
    if locale is None:
        # v1.8.2 reports this score on stderr during the same transcription. No audio replay.
        score = re.search(rb"auto-detected language: ([a-z]+) \(p = ([0-9]+\.[0-9]+)\)", run.stderr)
        if not score or score[1].decode("ascii") != language:
            return text, None
        probability = float(score[2])
    return text, language_candidate(text, language + "-IN", probability)


def synthesize_local(text: str, locale: str | None) -> bytes:
    language = locale or "hi-IN"
    if not local_tts_available(language):
        raise LocalUnavailable("A tested local voice is unavailable for this language")
    with tempfile.TemporaryDirectory(prefix="nagrik-tts-") as work:
        target = Path(work) / "reply.wav"
        try:
            result = subprocess.run(
                ["espeak-ng", "-b", "1", "-s", "150", "-v", VOICES[language], "-w", str(target), "--stdin"],
                input=text.encode("utf8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12,
            )
            if result.returncode or not target.exists():
                raise LocalUnavailable("Local speech playback is unavailable")
            return target.read_bytes()
        except (OSError, subprocess.TimeoutExpired):
            raise LocalUnavailable("Local speech playback is unavailable") from None
