"""Persist citizen review, explicit approval and the two PDFs in caller-owned transactions."""

import hashlib
import json
from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ApplicationStatus,
    Approval,
    ArtifactKind,
    DemoSession,
    DraftArtifact,
    ReviewSnapshot,
)
from app.registry import load_workflow
from app.storage import StaleRevision, lock_session


def _review_payload(session: DemoSession) -> dict[str, Any]:
    if not session.locale or not session.service_id or not session.jurisdiction_id:
        raise ValueError("Choose a language, service and jurisdiction before review.")
    workflow = load_workflow(session.service_id, session.jurisdiction_id)
    return {
        "fields": deepcopy(session.fields),
        "locale": session.locale,
        "service_id": workflow.service_id,
        "jurisdiction_id": workflow.jurisdiction_id,
        "checklist": [item.model_dump(mode="json") for item in workflow.checklist],
        "source_version": workflow.source_version,
        "config_version": workflow.version,
        "config_hash": workflow.config_hash,
    }


def _snapshot_hash(session: DemoSession, payload: dict[str, Any]) -> str:
    content = {
        "session_id": str(session.session_id),
        "revision": session.revision,
        "payload": payload,
    }
    canonical = json.dumps(
        content, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def prepare_review(db: Session, session_id: UUID, expected_revision: int) -> ReviewSnapshot:
    session = lock_session(db, session_id)
    if session.revision != expected_revision:
        raise StaleRevision("The application changed before review.")
    payload = _review_payload(session)
    previous = db.get(ReviewSnapshot, (session_id, session.revision))
    config_changed = session.config_hash != payload["config_hash"]
    if (
        previous is not None
        and not config_changed
        and previous.snapshot_hash == _snapshot_hash(session, payload)
    ):
        return previous

    # A new workflow version or changed content cannot replace a citizen's existing snapshot.
    if config_changed or previous is not None:
        session.revision += 1
    session.config_hash = payload["config_hash"]
    session.status = ApplicationStatus.READY_FOR_REVIEW
    snapshot = ReviewSnapshot(
        session_id=session_id, revision=session.revision,
        snapshot_hash=_snapshot_hash(session, payload), payload=payload,
    )
    db.add(snapshot)
    db.flush()
    return snapshot


def _require_current_review(db: Session, session: DemoSession) -> None:
    snapshot = db.get(ReviewSnapshot, (session.session_id, session.revision))
    if snapshot is None or session.status == ApplicationStatus.DRAFT:
        raise StaleRevision("Present the current application for review first.")
    payload = _review_payload(session)
    if (
        session.config_hash != payload["config_hash"]
        or snapshot.snapshot_hash != _snapshot_hash(session, payload)
    ):
        raise StaleRevision("The reviewed information changed. Present a new review.")


def approve_review(db: Session, session_id: UUID, revision: int, snapshot_hash: str) -> Approval:
    session = lock_session(db, session_id)
    if session.revision != revision:
        raise StaleRevision("The application changed after this review.")
    _require_current_review(db, session)
    existing = db.scalar(select(Approval).where(
        Approval.session_id == session_id, Approval.revision == revision,
        Approval.snapshot_hash == snapshot_hash,
    ))
    if existing is not None:
        return existing

    # Use the hash supplied at approval; PostgreSQL checks it against the reviewed tuple.
    approval = Approval(session_id=session_id, revision=revision, snapshot_hash=snapshot_hash)
    db.add(approval)
    session.status = ApplicationStatus.USER_APPROVED
    db.flush()
    return approval


def store_pdfs(
    db: Session, session_id: UUID, approval_id: UUID, *, filled_application: bytes, demo_slip: bytes,
) -> None:
    session = lock_session(db, session_id)
    if session.status not in (ApplicationStatus.USER_APPROVED, ApplicationStatus.DRAFT_GENERATED):
        raise StaleRevision("Approve the current application before storing its PDFs.")
    approval = db.scalar(select(Approval).where(
        Approval.approval_id == approval_id, Approval.session_id == session_id,
        Approval.revision == session.revision,
    ))
    if approval is None:
        raise StaleRevision("This approval does not cover the current session and revision.")
    _require_current_review(db, session)

    requested = {
        ArtifactKind.FILLED_APPLICATION: filled_application,
        ArtifactKind.DEMO_SLIP: demo_slip,
    }
    stored = dict(db.execute(select(DraftArtifact.kind, DraftArtifact.pdf_bytes).where(
        DraftArtifact.approval_id == approval_id,
    )).all())
    if any(requested[kind] != content for kind, content in stored.items()):
        raise ValueError("Different PDF bytes already exist for this approval.")
    for kind, content in requested.items():
        if kind not in stored:
            db.add(DraftArtifact(approval_id=approval_id, kind=kind, pdf_bytes=content))
    session.status = ApplicationStatus.DRAFT_GENERATED
    db.flush()
