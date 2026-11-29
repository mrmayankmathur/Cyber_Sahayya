"""Validate microphone audio and serve checksum-verified synthetic sample recordings."""

import hashlib
import io
import json
import shutil
import subprocess
import wave
from array import array
from functools import lru_cache
from pathlib import Path

import webrtcvad


SAMPLE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "speech"
PCM_RATE = 16000
MAX_SECONDS = 25


class NoSpeech(ValueError):
    """The recording did not contain a usable spoken answer."""


class LocalUnavailable(RuntimeError):
    """A required audio decoder or public sample could not be loaded."""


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
    # WebRTC detects speech activity in 30 ms frames. Also require voiced
    # frames: full-volume white noise can trigger WebRTC on its own.
    detector = webrtcvad.Vad(3)
    frame_bytes = PCM_RATE * 30 // 1000 * 2
    voiced = 0
    for start in range(0, len(pcm) - frame_bytes + 1, frame_bytes):
        frame = pcm[start:start + frame_bytes]
        if not detector.is_speech(frame, PCM_RATE):
            continue
        samples = array("h", frame)
        crossings = sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:]))
        if any(samples) and crossings < 0.35 * len(samples):
            voiced += 1
            if voiced >= 3:
                return _wav(pcm)
    raise NoSpeech("No clear speech. Please say the same answer again.")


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
