import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, computed_field
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app import APP_NAME, engine, local_speech, providers
from app.database import SessionLocal
from app.dialogue import recognition_locale as stt_locale
from app.knowledge import RuleAnswer
from app.models import ApplicationStatus
from app.session_cookie import csrf_token, request_rejection, session_secret, set_session_cookie
from app.storage import Consent, FieldValue, SessionBusy, SessionUnavailable, StaleRevision, purge_expired
from app.turn_input import Digest, IncomingTurn, TurnInput, read_turn


def sweep() -> None:
    with SessionLocal.begin() as db:
        purge_expired(db)


async def periodic_sweep() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            await run_in_threadpool(sweep)
        except SQLAlchemyError as exc:
            logging.getLogger(__name__).error("Expired-session purge failed (%s)", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(sweep)
    await run_in_threadpool(providers.verify_configured_models)
    task = asyncio.create_task(periodic_sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title=APP_NAME, lifespan=lifespan)
Secret = Annotated[str, Depends(session_secret)]


class SessionCreated(BaseModel):
    session_id: UUID
    csrf_token: str
    revision: int
    expires_at: datetime


class SessionState(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    session_id: UUID
    locale: str | None
    service_id: str | None
    jurisdiction_id: str | None
    config_hash: str | None
    status: ApplicationStatus
    revision: int
    fields: dict[str, FieldValue]
    pending_context: dict[str, Any]
    consents: dict[str, Consent]
    expires_at: datetime

    @computed_field
    @property
    def recognition_locale(self) -> str | None:
        return stt_locale(self.locale, self.pending_context)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)


class CurrentSession(SessionState):
    csrf_token: str


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool


class VoiceConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow: StrictBool


class ApprovalRequest(Confirmation):
    revision: int = Field(ge=0)
    snapshot_hash: Digest


class ReviewResponse(BaseModel):
    revision: int
    snapshot_hash: Digest
    complete: bool
    missing_fields: list[str]
    display_text: str
    payload: dict


class ApprovalResponse(BaseModel):
    approval_id: UUID
    revision: int
    artifacts: dict[str, str]


class AudioLink(BaseModel):
    url: str
    media_type: str


class VoiceResponse(BaseModel):
    transcript: str
    system_action: str
    changed_fields: dict[str, FieldValue]
    revision: int
    locale: str | None
    display_text: str
    tts_text: str
    audio: AudioLink | None
    complete: bool | None = None
    snapshot_hash: Digest | None = None
    review: ReviewResponse | None = None
    approval: ApprovalResponse | None = None
    knowledge: RuleAnswer | None = None
    speech_meta: dict[str, str] | None = None


@app.middleware("http")
async def private_response(request: Request, call_next):
    response = request_rejection(request)
    if response is None:
        try:
            response = await call_next(request)
        except Exception as exc:
            # Provider, browser and database exceptions can contain citizen input.
            logging.getLogger(__name__).error("Application request failed (%s)", type(exc).__name__)
            response = JSONResponse({"detail": "Unable to complete this request"}, status_code=500)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(SessionUnavailable)
async def unauthorized(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=401)


@app.exception_handler(StaleRevision)
async def conflict(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(SessionBusy)
async def busy(request, exc):
    return JSONResponse({"detail": "Session is busy. Retry with the same turn ID."},
                        status_code=423, headers={"Retry-After": "1"})


@app.exception_handler(engine.MissingResource)
async def missing(request, exc):
    return JSONResponse({"detail": "No current artifact or audio for this session"}, status_code=404)


@app.exception_handler(engine.ArtifactRenderFailed)
async def render_unavailable(request, exc):
    return JSONResponse({"detail": "Could not prepare both PDFs. Retry this approval."},
                        status_code=503, headers={"Retry-After": "1"})


@app.exception_handler(providers.SpeechUnavailable)
async def speech_unavailable(request, exc):
    return speech_error(exc, 503)


@app.exception_handler(providers.UnclearSpeech)
async def unclear_speech(request, exc):
    return speech_error(exc, 422)


@app.exception_handler(providers.ConsentRequired)
async def consent_required(request, exc):
    return speech_error(exc, 403)


def speech_error(exc: providers.SpeechError, status: int) -> JSONResponse:
    return JSONResponse({"detail": str(exc), "speech_meta": {
        "stt_path": exc.stt_path, "llm_path": "none", "tts_path": "none",
    }}, status_code=status)


@app.get("/v1/voice-config")
def voice_config() -> dict:
    return providers.voice_config()


@app.get("/v1/voice-samples/{sample_id}")
def voice_sample(sample_id: str) -> Response:
    try:
        wav = local_speech.sample_bytes(sample_id)
    except (KeyError, ValueError):
        raise engine.MissingResource from None
    return Response(wav, media_type="audio/wav")


@app.post("/v1/sessions/current/voice-consent")
def voice_consent(secret: Secret, body: VoiceConsent) -> dict:
    return engine.voice_consent(secret, body.allow)


@app.post("/sessions", status_code=201, include_in_schema=False)
@app.post("/v1/sessions", status_code=201)
def start_session(request: Request, response: Response) -> SessionCreated:
    created, secret = engine.start()
    set_session_cookie(response, request, secret)
    return SessionCreated(**created, csrf_token=csrf_token(secret))


@app.get("/sessions/current", include_in_schema=False)
@app.get("/v1/sessions/current")
def read_session(secret: Secret) -> CurrentSession:
    state = SessionState.model_validate(engine.state(secret))
    return CurrentSession(**state.model_dump(), csrf_token=csrf_token(secret))


@app.delete("/sessions/current", status_code=204, include_in_schema=False)
@app.delete("/v1/sessions/current", status_code=204)
def delete_session(request: Request, secret: Secret, confirmation: Confirmation) -> Response:
    engine.remove(secret, confirmation.confirm)
    response = Response(status_code=204)
    set_session_cookie(response, request, None)
    return response


@app.post("/v1/voice-turns", response_model=VoiceResponse, response_model_exclude_unset=True,
          openapi_extra={"requestBody": {"required": True, "content": {
    "application/json": {"schema": TurnInput.model_json_schema(), "example": {
        "turn_id": "590ba4bd-3cb4-40c3-b7a9-558440f64753", "expected_revision": 0, "text": "Hindi"}},
    "multipart/form-data": {"schema": {"type": "object", "required": ["turn_id", "expected_revision"],
        "properties": {**TurnInput.model_json_schema()["properties"], "audio": {"type": "string", "format": "binary"}}}},
}}})
def voice_turn(secret: Secret, turn: Annotated[IncomingTurn, Depends(read_turn)]) -> dict:
    return engine.voice_turn(secret, turn)


@app.get("/v1/voice-turns/{turn_id}/audio")
def turn_audio(secret: Secret, turn_id: UUID) -> Response:
    wav, path = engine.speech(secret, turn_id)
    return Response(wav, media_type="audio/wav", headers={"X-TTS-Path": path})


@app.get("/v1/review", response_model=ReviewResponse)
def view_progress(secret: Secret) -> dict:
    return engine.progress(secret)


@app.post("/v1/review", response_model=ReviewResponse)
def present_review(secret: Secret, body: ReviewRequest) -> dict:
    return engine.progress(secret, body.expected_revision)


@app.post("/v1/approve", response_model=ApprovalResponse)
def approve(secret: Secret, body: ApprovalRequest) -> dict:
    return engine.approve(secret, body.revision, body.snapshot_hash, body.confirm)


@app.get("/v1/artifacts/{kind}")
def download(secret: Secret, kind: str, approval_id: UUID | None = None) -> Response:
    return Response(engine.download(secret, kind, approval_id), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{kind}.pdf"'})
