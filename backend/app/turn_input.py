import hashlib
import json
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
MAX_AUDIO = 8 * 1024 * 1024
MAX_MULTIPART = MAX_AUDIO + 64 * 1024


class _UploadLimit(MultiPartException):
    pass


@asynccontextmanager
async def _memory_form(request: Request):
    async def bounded_stream():
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_MULTIPART:
                raise _UploadLimit("Turn upload exceeds the size limit")
            yield chunk

    # Starlette normally spills uploads above 1 MiB to a temporary disk file.
    # The bound is checked before handing each chunk to the in-memory parser.
    parser = MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=5)
    parser.spool_max_size = MAX_MULTIPART
    form = await parser.parse()
    try:
        yield form
    finally:
        await form.close()


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


class TurnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn_id: UUID
    expected_revision: int = Field(ge=0)
    text: str | None = Field(default=None, min_length=1, max_length=2500)
    snapshot_hash: Digest | None = None
    sample_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,64}$")

    @field_validator("text", mode="before")
    @classmethod
    def normalize(cls, value):
        return normalize_text(value) if isinstance(value, str) else value


@dataclass(frozen=True)
class IncomingTurn:
    body: TurnInput
    audio: bytes | None = None
    content_type: str | None = None

    def fingerprint(self) -> str:
        identity = self.body.model_dump(mode="json", exclude={"turn_id"})
        if identity["sample_id"] is None:
            del identity["sample_id"]  # Preserve the request identity of existing sessions.
        identity["audio_sha256"] = hashlib.sha256(self.audio).hexdigest() if self.audio is not None else None
        identity["audio_type"] = self.content_type
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def read_turn(request: Request) -> IncomingTurn:
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    try:
        if content_type == "application/json":
            body = TurnInput.model_validate(await request.json())
            if body.text is None or body.sample_id is not None:
                raise ValueError("Text is required")
            return IncomingTurn(body)
        if content_type == "multipart/form-data":
            async with _memory_form(request) as form:
                if len(form.multi_items()) != len(form):
                    raise ValueError("Duplicate form field")
                data = dict(form)
                upload = data.pop("audio", None)
                body = TurnInput.model_validate(data)
                if upload is None and body.text is not None and body.sample_id is None:
                    return IncomingTurn(body)
                if not isinstance(upload, UploadFile) or body.text is not None:
                    raise ValueError("Supply one input")
                media = (upload.content_type or "").partition(";")[0].strip().lower()
                if not media.startswith("audio/") and media not in ("video/webm", "application/octet-stream"):
                    raise HTTPException(415, "Unsupported audio content type")
                audio = await upload.read(MAX_AUDIO + 1)
                if not audio:
                    raise ValueError("Empty audio")
                if len(audio) > MAX_AUDIO:
                    raise HTTPException(413, "Audio exceeds the 8 MiB turn limit")
                return IncomingTurn(body, audio, media)
    except _UploadLimit:
        raise HTTPException(413, "Turn upload exceeds the size limit") from None
    except (ValueError, ValidationError, MultiPartException):
        raise HTTPException(422, "Expected a turn ID, revision and exactly one text or audio input") from None
    raise HTTPException(415, "Use application/json or multipart/form-data")
