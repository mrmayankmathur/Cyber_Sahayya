"""Fixed, nonpersonal Bulbul announcements for a successfully generated PDF pair."""

import hashlib
import json
from functools import cache

from app.registry import FIXTURE_DIR


_DIR = FIXTURE_DIR / "speech" / "completion"


@cache
def _manifest() -> dict:
    return json.loads((_DIR / "manifest.json").read_text(encoding="utf-8"))


def completion_clip(locale: str) -> dict:
    return _manifest()[locale]


@cache
def completion_audio(locale: str) -> bytes:
    clip = completion_clip(locale)
    content = (_DIR / f"{locale}.wav").read_bytes()
    if hashlib.sha256(content).hexdigest() != clip["sha256"]:
        raise ValueError("Bundled completion audio failed verification")
    return content
