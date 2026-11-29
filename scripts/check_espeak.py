"""Probe the installed eSpeak NG voice for each target locale using synthetic greetings."""
import json
import subprocess
import tempfile
import wave
from pathlib import Path


GREETINGS = {
    "as": "নমস্কাৰ", "bn": "নমস্কার", "brx": "खुलुमबाय", "doi": "नमस्कार", "gu": "નમસ્તે",
    "hi": "नमस्ते", "kn": "ನಮಸ್ಕಾರ", "ks": "آداب", "kok": "नमस्कार", "mai": "प्रणाम",
    "ml": "നമസ്കാരം", "mni": "ꯈꯨꯔꯨꯝꯖꯔꯤ", "mr": "नमस्कार", "ne": "नमस्ते", "od": "ନମସ୍କାର",
    "pa": "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "sa": "नमस्ते", "sat": "ᱡᱚᱦᱟᱨ", "sd": "سلام", "ta": "வணக்கம்",
    "te": "నమస్కారం", "ur": "آداب", "en": "Hello",
}


def check_voices():
    with tempfile.TemporaryDirectory() as work:
        for locale, greeting in GREETINGS.items():
            speaker = "or" if locale == "od" else locale
            path = Path(work) / f"{speaker}.wav"
            run = subprocess.run(["espeak-ng", "-b", "1", "-v", speaker, "-w", str(path), "--stdin"],
                                 input=greeting.encode(), capture_output=True, timeout=15)
            duration = None
            if run.returncode == 0:
                with wave.open(str(path)) as audio:
                    if any(audio.readframes(audio.getnframes())):
                        duration = round(audio.getnframes() / audio.getframerate(), 3)
            print(json.dumps({"locale": locale + "-IN", "speaker": speaker, "greeting": greeting,
                              "non_silent_wav_seconds": duration, "exit": run.returncode}, ensure_ascii=False))


if __name__ == "__main__":
    check_voices()
