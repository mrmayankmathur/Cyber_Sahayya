"""Persist citizen review, explicit approval and the two PDFs in caller-owned transactions."""

import hashlib
import json
from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.completion import completion_clip
from app.dialogue import display_value, localized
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
    workflow = load_workflow(session.service_id, session.jurisdiction_id)
    service = session.fields.get("service", {})
    area = session.fields.get("jurisdiction", {})
    service_id = service.get("value") if service.get("confirmed") else None
    jurisdiction_id = area.get("value") if service_id and area.get("confirmed") else None
    routed = bool(service_id and jurisdiction_id)
    # The workflow's form, checklist and sources apply only once the citizen has identified the route.
    relevant = {key: spec for key, spec in workflow.demo_fields.items()
                if routed or key in session.fields or key == "service" or (key == "jurisdiction" and service_id)}
    missing = [key for key, spec in relevant.items()
               if spec.required and not session.fields.get(key, {}).get("confirmed")]
    if not session.locale:
        missing.insert(0, "locale")
    mapping_keys = {"section", "target", "role", "source", "label"} if routed else {"label", "role"}
    mapping = {key: spec.model_dump(mode="json", include=mapping_keys) for key, spec in relevant.items()}
    sections = list(dict.fromkeys(mapping[key]["section"] for key in mapping
                                 if routed and session.fields.get(key, {}).get("origin") == "example_profile"))
    checklist = []
    for item in workflow.checklist if routed else []:
        entry = session.fields.get(item.availability_field, {})
        checklist.append({**item.model_dump(mode="json"), "availability": entry.get("value", "UNKNOWN"),
                          "confirmed": entry.get("confirmed", False)})
    return {
        "fields": deepcopy(session.fields),
        "locale": session.locale,
        "service_id": service_id,
        "jurisdiction_id": jurisdiction_id,
        "area": {"district": workflow.district, "subdivision": workflow.subdivision} if routed else {},
        "checklist": checklist,
        "official_coverage": [note.model_dump() for note in workflow.official_coverage] if routed else [],
        "document_guidance": [note.model_dump() for note in workflow.document_guidance] if routed else [],
        "complete": routed and not missing,
        "missing_fields": missing,
        "field_mapping": mapping,
        "field_order": list(mapping),
        "example_profile_sections": sections,
        "sources": {key: src.model_dump(mode="json") for key, src in workflow.sources.items()} if routed else {},
        "source_version": workflow.source_version if routed else None,
        "config_version": workflow.version if routed else None,
        "config_hash": workflow.config_hash if routed else None,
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


def approval_question(locale: str | None) -> str:
    return localized(locale, "क्या आप इस डेमो मसौदे को मंज़ूरी देते हैं?", "Do you approve this demo draft?",
                     "இந்த விண்ணப்ப வரைவுக்கு ஒப்புதல் அளிக்கிறீர்களா?")


def review_summary(payload: dict, *, generated: bool = False) -> str:
    locale = payload["locale"]
    lang = (locale or "hi-IN").split("-")[0]
    lines = [localized(locale, "आपके मसौदे का सारांश।", "Your draft so far.", "உங்கள் வரைவின் சுருக்கம்.")]
    imported = []
    for key in payload["field_order"]:
        field = payload["fields"].get(key)
        if field is None:
            continue
        mapping = payload["field_mapping"][key]
        label = mapping["label"][lang]
        value = display_value(field["value"], locale)
        if not field["confirmed"]:
            value += " (" + localized(locale, "पुष्टि बाकी", "unconfirmed", "இன்னும் உறுதிசெய்யவில்லை") + ")"
        lines.append(f"{label} — {value}.")
        if field.get("origin") == "example_profile":
            imported.append(label)
    if imported:
        prefix = localized(locale, "उदाहरण प्रोफ़ाइल से भरे गए भाग", "Sections filled from the example profile",
                           "மாதிரி விவரங்களிலிருந்து நிரப்பிய பகுதிகள்")
        lines.append(f"{prefix} — {', '.join(imported)}.")
    if payload["complete"]:
        lines.append(completion_clip(locale)["text"] if generated else approval_question(locale))
    else:
        pending = [payload["field_mapping"][key]["label"][lang] if key in payload["field_mapping"]
                   else localized(locale, "भाषा", "Language", "மொழி") for key in payload["missing_fields"]]
        lines.append(localized(locale, "अभी इनकी पुष्टि बाकी है", "Still to confirm", "உறுதிசெய்ய வேண்டியவை")
                     + " — " + ", ".join(pending) + ".")
        lines.append(localized(locale, "आगे बढ़ने के लिए ‘जारी रखो’ कहें।", "Say 'continue' to return to the form.",
                               "விண்ணப்பத்தைத் தொடர ‘தொடருங்கள்’ என்று சொல்லுங்கள்."))
    return " ".join(lines)


def review_result(revision: int, digest: str, payload: dict, display_text: str | None = None) -> dict:
    return {"revision": revision, "snapshot_hash": digest, "payload": payload,
            "complete": payload["complete"], "missing_fields": payload["missing_fields"],
            "display_text": display_text if display_text is not None else review_summary(payload)}


def current_progress(session: DemoSession) -> dict:
    payload = _review_payload(session)
    if payload["config_hash"] != session.config_hash:
        raise StaleRevision("Use POST /v1/review to review the updated workflow")
    return review_result(session.revision, _snapshot_hash(session, payload), payload,
                         review_summary(payload, generated=session.status == ApplicationStatus.DRAFT_GENERATED))


def prepare_review(db: Session, session_id: UUID, expected_revision: int) -> ReviewSnapshot:
    session = lock_session(db, session_id)
    if session.revision != expected_revision:
        raise StaleRevision("The application changed before review.")
    payload = _review_payload(session)
    previous = db.get(ReviewSnapshot, (session_id, session.revision))
    config_changed = session.config_hash != payload["config_hash"]
    snapshot = previous
    if previous is None or config_changed or previous.snapshot_hash != _snapshot_hash(session, payload):
        if config_changed or previous is not None:
            session.revision += 1
        session.config_hash = payload["config_hash"]
        session.status = ApplicationStatus.READY_FOR_REVIEW if payload["complete"] else ApplicationStatus.DRAFT
        snapshot = ReviewSnapshot(
            session_id=session_id, revision=session.revision,
            snapshot_hash=_snapshot_hash(session, payload), payload=payload,
        )
        db.add(snapshot)
    if payload["complete"] and session.status != ApplicationStatus.DRAFT_GENERATED:
        session.pending_context = {
            "phase": "REVIEW", "previous_question": review_summary(payload),
            "awaiting_confirmation": "final_approval", "review_revision": session.revision,
            "snapshot_hash": snapshot.snapshot_hash,
        }
    elif not payload["complete"]:
        session.pending_context = {**session.pending_context, "phase": "PARTIAL_REVIEW",
                                   "previous_question": review_summary(payload)}
    db.flush()
    return snapshot


def require_current_review(db: Session, session: DemoSession) -> ReviewSnapshot:
    snapshot = db.get(ReviewSnapshot, (session.session_id, session.revision))
    if snapshot is None or not snapshot.payload.get("complete") or session.status == ApplicationStatus.DRAFT:
        raise StaleRevision("Present the current application for review first.")
    payload = _review_payload(session)
    if (
        session.config_hash != payload["config_hash"]
        or snapshot.payload != payload
        or snapshot.snapshot_hash != _snapshot_hash(session, snapshot.payload)
    ):
        raise StaleRevision("The reviewed information changed. Present a new review.")
    return snapshot


def approve_review(db: Session, session_id: UUID, revision: int, snapshot_hash: str) -> Approval:
    session = lock_session(db, session_id)
    if session.revision != revision:
        raise StaleRevision("The application changed after this review.")
    snapshot = require_current_review(db, session)
    if snapshot.snapshot_hash != snapshot_hash:
        raise StaleRevision("Explicit approval must identify the current final review.")
    existing = db.scalar(select(Approval).where(
        Approval.session_id == session_id, Approval.revision == revision,
        Approval.snapshot_hash == snapshot_hash,
    ))
    if existing is not None:
        return existing
    context = session.pending_context
    if (context.get("phase"), context.get("review_revision"), context.get("snapshot_hash")) != (
        "REVIEW", revision, snapshot_hash,
    ):
        raise StaleRevision("Explicit approval must identify the current final review.")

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
    require_current_review(db, session)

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
    session.pending_context = {"phase": "COMPLETED", "previous_question": completion_clip(session.locale)["text"]}
    db.flush()
