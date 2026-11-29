"""Transaction-scoped operations for one citizen and one application."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models import ApplicationStatus, DemoSession, VoiceTurn
from app.registry import load_workflow


SESSION_TTL = timedelta(hours=24)


class StorageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReviewedField(StorageInput):
    confirmed: StrictBool
    origin: Literal["example_profile"] | None = None


class TextField(ReviewedField):
    type: Literal["text"]
    value: StrictStr


class IntegerField(ReviewedField):
    type: Literal["integer"]
    value: StrictInt


FieldValue = Annotated[TextField | IntegerField, Field(discriminator="type")]


class PendingContext(StorageInput):
    phase: str
    previous_question: str | None
    awaiting_confirmation: str | None


class Consent(StorageInput):
    purpose: str = Field(min_length=1)
    choice: StrictBool
    version: str = Field(min_length=1)
    timestamp: AwareDatetime


class TurnUpdate(StorageInput):
    expected_revision: int = Field(ge=0)
    # A bootstrap turn can precede language selection. Omission preserves a pinned locale.
    locale: str | None = Field(default=None, min_length=1)
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    pending_context: PendingContext
    consents: dict[str, Consent] = Field(default_factory=dict)
    reply_text: str


class TurnOutcome(StorageInput):
    reply_text: str
    locale: str | None
    revision: int = Field(ge=0)


class StaleRevision(ValueError):
    """The caller needs the current draft before applying this operation."""


class SessionBusy(Exception):
    """Another transaction is committing a mutation for this citizen."""


class SessionUnavailable(Exception):
    """The secret or the active session could not be resolved."""


def hash_secret(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8")).digest()


def create_session(db: Session) -> tuple[DemoSession, str]:
    secret = secrets.token_urlsafe(32)
    session = DemoSession(
        token_hash=hash_secret(secret),
        pending_context={"phase": "select_locale", "previous_question": None, "awaiting_confirmation": None},
        expires_at=datetime.now(UTC) + SESSION_TTL,
    )
    db.add(session)
    db.flush()
    return session, secret


def lock_session(db: Session, session_id: UUID) -> DemoSession:
    # Re-read even if another operation loaded the row into the identity map earlier.
    try:
        session = db.scalar(
            select(DemoSession).where(DemoSession.session_id == session_id)
            .with_for_update(nowait=True).execution_options(populate_existing=True)
        )
    except OperationalError as exc:
        if getattr(exc.orig, "sqlstate", None) == "55P03":
            raise SessionBusy from exc
        raise
    if session is None or session.expires_at <= datetime.now(UTC):
        raise SessionUnavailable("Session is missing or expired")
    return session


def record_turn(
    db: Session, session_id: UUID, turn_id: UUID, request_payload: bytes, update: TurnUpdate,
) -> dict:
    """Apply a field patch and save its replayable reply in the same transaction."""
    session = lock_session(db, session_id)
    digest = hashlib.sha256(request_payload).hexdigest()
    previous = db.get(VoiceTurn, (session_id, turn_id))
    if previous:
        if previous.payload_hash != digest:
            raise ValueError("Turn ID already used for different input")
        return previous.response_json
    if session.revision != update.expected_revision:
        raise StaleRevision("The draft changed before this turn")

    locale = session.locale if update.locale is None else update.locale
    workflow = load_workflow(session.service_id, session.jurisdiction_id)
    apply_fields(session, workflow, update.fields, locale)
    session.pending_context = update.pending_context.model_dump()
    session.consents = {
        **session.consents,
        **{k: v.model_dump(mode="json") for k, v in update.consents.items()},
    }
    # Only the reply needed for replay crosses the voice provider/storage boundary.
    outcome = TurnOutcome(
        reply_text=update.reply_text, locale=session.locale, revision=session.revision,
    ).model_dump()
    db.add(VoiceTurn(
        session_id=session_id, turn_id=turn_id, payload_hash=digest, response_json=outcome,
    ))
    db.flush()
    return outcome


def apply_fields(session, workflow, patch: dict[str, FieldValue], locale: str | None) -> dict:
    """Install only actual changes, advancing the entire reviewed content by one revision."""
    changed = {}
    for name, field in patch.items():
        if workflow.fields.get(name) != field.type:
            raise ValueError(f"Field does not match the service registry: {name}")
        value = field.model_dump(exclude_none=True)
        if session.fields.get(name) != value:
            changed[name] = value
    fields = {**session.fields, **changed}
    for key, supported in (("service", workflow.service_id), ("jurisdiction", workflow.jurisdiction_id)):
        if key in changed and changed[key]["value"] != supported:
            raise ValueError(f"Unsupported {key} for this workflow")
    service_id = workflow.service_id if fields.get("service", {}).get("confirmed") else None
    jurisdiction_id = workflow.jurisdiction_id if service_id and fields.get("jurisdiction", {}).get("confirmed") else None
    config_hash = workflow.config_hash if service_id and jurisdiction_id else None
    session.service_id = service_id
    session.jurisdiction_id = jurisdiction_id
    if changed or locale != session.locale or config_hash != session.config_hash:
        session.fields = fields
        session.locale = locale
        session.config_hash = config_hash
        session.revision += 1
        session.status = ApplicationStatus.DRAFT
    return changed


def purge_expired(db: Session) -> int:
    result = db.execute(
        delete(DemoSession).where(DemoSession.expires_at <= func.statement_timestamp())
        .execution_options(synchronize_session=False)
    )
    return result.rowcount
