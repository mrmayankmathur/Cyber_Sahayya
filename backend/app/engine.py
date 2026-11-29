"""Citizen operations scoped to the current browser session cookie."""

import base64
import binascii
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import local_speech, providers
from app.artifacts import render_artifacts
from app.completion import completion_audio, completion_clip
from app.database import SessionLocal
from app.dialogue import direct_request, language_turn, plan_turn, recognition_locale, refreshed_intake_context
from app.knowledge import RuleAnswer, answer_rule_question
from app.spoken import tts_text
from app.models import ApplicationStatus, Approval, ArtifactKind, DemoSession, DraftArtifact, ReviewSnapshot, VoiceTurn
from app.registry import load_workflow
from app.review import (
    approval_question, approve_review, current_progress, prepare_review, require_current_review,
    review_result, review_summary, store_pdfs,
)
from app.storage import (
    FieldValue, SessionBusy, SessionUnavailable, StaleRevision, apply_fields, create_session, hash_secret, lock_session,
)
from app.turn_input import IncomingTurn, normalize_text


class MissingResource(Exception):
    pass


class ArtifactRenderFailed(Exception):
    pass


FIELDS = TypeAdapter(dict[str, FieldValue])
ARTIFACTS = {"filled_application": ArtifactKind.FILLED_APPLICATION, "demo_slip": ArtifactKind.DEMO_SLIP}


def _citizen(db: Session, secret: str) -> DemoSession:
    row = db.scalar(select(DemoSession).where(
        DemoSession.token_hash == hash_secret(secret), DemoSession.expires_at > func.clock_timestamp(),
    ))
    if row is None:
        raise SessionUnavailable("A current session secret is required")
    return row


def start() -> tuple[dict, str]:
    with SessionLocal.begin() as db:
        row, secret = create_session(db)
        return {"session_id": row.session_id, "expires_at": row.expires_at, "revision": row.revision}, secret


def state(secret: str) -> DemoSession:
    with SessionLocal() as db:
        row = _citizen(db, secret)
        # Project neutral prompts for sessions opened before the intake change.
        # Reading the session must not advance its revision or change its pending turn.
        db.expunge(row)
    context = refreshed_intake_context(load_workflow(row.service_id, row.jurisdiction_id),
                                       row.fields, row.pending_context, row.locale)
    if context:
        row.pending_context = context
    row.service_id = _declared(row.fields, "service")
    row.jurisdiction_id = _declared(row.fields, "jurisdiction") if row.service_id else None
    if not row.jurisdiction_id:
        row.config_hash = None
    return row


def remove(secret: str, confirmed: bool) -> None:
    with SessionLocal.begin() as db:
        row = _citizen(db, secret)
        if not confirmed:
            raise StaleRevision("Confirm deletion of this session and its documents")
        db.delete(lock_session(db, row.session_id))


def voice_consent(secret: str, allow: bool) -> dict:
    with SessionLocal.begin() as db:
        row = lock_session(db, _citizen(db, secret).session_id)
        consent = {"purpose": "Send microphone audio to Sarvam to convert speech to text",
                   "choice": allow, "version": "sarvam-stt-v1", "timestamp": datetime.now(UTC).isoformat()}
        row.consents = {**row.consents, "external_voice": consent}
        return consent


def progress(secret: str, expected_revision: int | None = None) -> dict:
    with SessionLocal.begin() as db:
        row = _citizen(db, secret)
        if expected_revision is None:
            return current_progress(row)
        snapshot = prepare_review(db, row.session_id, expected_revision)
        return review_result(snapshot.revision, snapshot.snapshot_hash, snapshot.payload,
                             review_summary(snapshot.payload, generated=row.status == ApplicationStatus.DRAFT_GENERATED))


def _approve(db: Session, row: DemoSession, revision: int, digest: str) -> dict:
    approval = approve_review(db, row.session_id, revision, digest)
    if row.status != ApplicationStatus.DRAFT_GENERATED:
        snapshot = db.execute(select(ReviewSnapshot).where(
            ReviewSnapshot.session_id == approval.session_id, ReviewSnapshot.revision == approval.revision,
            ReviewSnapshot.snapshot_hash == approval.snapshot_hash,
        )).scalar_one()
        try:
            application, slip = render_artifacts(snapshot.payload, f"DEMO-{approval.approval_id}", datetime.now(UTC))
            if not all(pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF") for pdf in (application, slip)):
                raise ValueError("Incomplete PDF pair")
        except Exception:
            # Chromium errors may contain page text. Roll back both files without logging the document.
            raise ArtifactRenderFailed from None
        store_pdfs(db, row.session_id, approval.approval_id, filled_application=application, demo_slip=slip)
    return {
        "approval_id": str(approval.approval_id), "revision": revision,
        "artifacts": {name: f"/v1/artifacts/{name}?approval_id={approval.approval_id}" for name in ARTIFACTS},
    }


def approve(secret: str, revision: int, digest: str, confirmed: bool) -> dict:
    with SessionLocal.begin() as db:
        row = _citizen(db, secret)
        if not confirmed:
            raise StaleRevision("Explicit confirmation of this review is required")
        return _approve(db, row, revision, digest)


def download(secret: str, kind: str, approval_id: UUID | None) -> bytes:
    with SessionLocal() as db:
        row = _citizen(db, secret)
        if kind not in ARTIFACTS or row.status != ApplicationStatus.DRAFT_GENERATED:
            raise MissingResource
        snapshot = require_current_review(db, row)
        query = select(DraftArtifact.pdf_bytes).join(Approval).join(
            DemoSession, DemoSession.session_id == Approval.session_id,
        ).where(
            DemoSession.session_id == row.session_id, DemoSession.revision == Approval.revision,
            Approval.revision == snapshot.revision, Approval.snapshot_hash == snapshot.snapshot_hash,
            DraftArtifact.kind == ARTIFACTS[kind],
            DemoSession.status == ApplicationStatus.DRAFT_GENERATED, DemoSession.expires_at > func.clock_timestamp(),
        )
        if approval_id is not None:
            query = query.where(Approval.approval_id == approval_id)
        content = db.scalar(query)
        if content is None:
            raise MissingResource
        return content


def _present(db, row, turn_id, stored):
    """Rebuild linked immutable data without copying a second snapshot or any audio into a turn."""
    result = dict(stored)
    has_audio = result.pop("has_audio", False)
    result["audio"] = {"url": f"/v1/voice-turns/{turn_id}/audio", "media_type": "audio/wav"} if has_audio else None
    if result.get("system_action") == "review":
        snap = db.get(ReviewSnapshot, (row.session_id, result["revision"]))
        result["review"] = review_result(snap.revision, snap.snapshot_hash, snap.payload, result["display_text"])
    return result


def _replay_or_check_revision(db: Session, row: DemoSession, turn: IncomingTurn, digest: str):
    saved = db.get(VoiceTurn, (row.session_id, turn.body.turn_id))
    if saved is not None:
        if digest != saved.payload_hash:
            raise StaleRevision("Turn ID already used for different input")
        receipt = saved.response_json
        stage = receipt.get("recognition_stage")
        if stage == "started":
            if saved.created_at < datetime.now(UTC) - timedelta(minutes=2):
                raise providers.SpeechUnavailable("This recording was interrupted. Please make a new recording.")
            raise SessionBusy
        if stage == "unclear":
            raise providers.UnclearSpeech(receipt["detail"], stt_path=receipt.get("path", "unknown"))
        if stage == "unavailable":
            raise providers.SpeechUnavailable(receipt["detail"], stt_path=receipt.get("path", "unknown"))
        if stage != "recognized":
            return _present(db, row, turn.body.turn_id, receipt)
    if row.revision != turn.body.expected_revision:
        raise StaleRevision("This turn's expected revision is stale")
    return None


def _checked_turn(db: Session, secret: str, turn: IncomingTurn, digest: str):
    row = _citizen(db, secret)
    # Answer committed replays and conflicts even while another writer holds the row.
    previous = _replay_or_check_revision(db, row, turn, digest)
    if previous is not None:
        return row, previous
    row = lock_session(db, row.session_id)
    # A second writer may have committed between the optimistic read and this lock.
    return row, _replay_or_check_revision(db, row, turn, digest)


def _audio_receipt(key, digest, values):
    # Only recognition metadata is committed here. No workflow state changes until the final turn.
    with SessionLocal.begin() as db:
        active = select(DemoSession.session_id).where(
            DemoSession.session_id == key[0], DemoSession.expires_at > func.clock_timestamp(),
        )
        updated = db.scalar(update(VoiceTurn).where(
            VoiceTurn.session_id.in_(active), VoiceTurn.turn_id == key[1], VoiceTurn.payload_hash == digest,
        ).values(response_json=values).returning(VoiceTurn.turn_id))
        if updated is None:
            raise SessionUnavailable("The recording's session is no longer available")


def _recognize(turn, locale, key, digest, observed):
    try:
        if turn.body.sample_id:
            try:
                text, detected = local_speech.transcribe_sample(turn.body.sample_id, turn.audio)
            except (KeyError, ValueError):
                raise providers.UnclearSpeech("This recording does not match the selected sample.",
                                              stt_path="sample-replay") from None
            rec = providers.Recognition(text, detected, "sample-replay")
        else:
            rec = providers.transcribe(turn.audio, turn.content_type, locale)
        text = normalize_text(rec.text)
        if not 0 < len(text) <= 2500:
            raise providers.UnclearSpeech(stt_path=rec.path)
    except (providers.UnclearSpeech, providers.SpeechUnavailable) as exc:
        detail = str(exc) or {
            "hi-IN": "आवाज़ साफ़ नहीं थी। कृपया वही बात दोबारा बोलें।",
            "ta-IN": "குரல் தெளிவாக இல்லை. மீண்டும் சொல்லுங்கள்.",
        }.get(locale, "I couldn't hear that clearly. Please repeat or type your answer.")
        if isinstance(exc, providers.SpeechUnavailable):
            detail = {
                "hi-IN": "इस रिकॉर्डिंग के शब्द समझ नहीं आए। फिर से बोलें या अपना जवाब लिखें।",
                "ta-IN": "இந்தப் பதிவின் சொற்களைப் புரிந்துகொள்ள முடியவில்லை. மீண்டும் பேசவும் அல்லது பதிலை எழுதவும்.",
            }.get(locale, detail)
        _audio_receipt(key, digest, {"recognition_stage": "unclear" if isinstance(exc, providers.UnclearSpeech)
                                    else "unavailable", "detail": detail, "path": exc.stt_path})
        raise type(exc)(detail, stt_path=exc.stt_path) from None
    receipt = {"recognition_stage": "recognized", "text": text, "detected": rec.locale,
               "path": rec.path, "observed_at": observed}
    _audio_receipt(key, digest, receipt)
    return receipt


def _guidance(fields, text, locale):
    # Old sessions may contain default route IDs. Guidance uses only the citizen's choices.
    return answer_rule_question(direct_request(text), service=_declared(fields, "service"),
                                jurisdiction=_declared(fields, "jurisdiction"), locale=locale)


def _opening_intake(workflow, fields, context, locale, text):
    if _guidance(fields, text, locale) is not None:
        return None
    intake = plan_turn(workflow, fields, context, locale, text)
    return intake if {"service", "jurisdiction", "last_month_income_inr"}.intersection(intake.fields) else None


def _interpret(workflow, fields, context, locale, text, recording, detected):
    if not locale:
        plan, speech_locale = language_turn(workflow, fields, context, text, recording=recording, detected=detected)
        # Keep a volunteered goal or income across the first language prompt.
        opening = context.get("opening_statement") or context.get("opening_income_statement")
        if plan.locale and opening and context.get("detected_locale") in (None, plan.locale):
            plan = _opening_intake(workflow, fields, plan.context, plan.locale, opening) or plan
        elif not plan.locale and (plan.action == "confirm_language" or (not recording and not context.get("detected_locale"))):
            if _opening_intake(workflow, fields, {}, speech_locale, text):
                plan = replace(plan, context={**plan.context, "opening_statement": text})
        return plan, speech_locale, "deterministic"
    knowledge = _guidance(fields, text, locale)
    if knowledge is not None:
        return knowledge, locale, "deterministic"
    plan = plan_turn(workflow, fields, context, locale, text)
    path = "deterministic"
    if plan.action == "clarify":
        path = providers.llm_path()
        proposed = providers.propose(text, context, locale)
        if proposed is not None:
            plan = plan_turn(workflow, fields, context, locale, text, proposed)
    return plan, plan.locale or locale or "hi-IN", path


def _declared(fields: dict, name: str) -> str | None:
    field = fields.get(name, {})
    return field.get("value") if field.get("confirmed") else None


def _apply_plan(db, row, workflow, plan, turn):
    previous_phase = row.pending_context.get("phase")
    changed = apply_fields(row, workflow, FIELDS.validate_python(plan.fields), plan.locale)
    action, reply, extra = plan.action, plan.text, {}
    if action == "approve":
        if not turn.body.snapshot_hash:
            raise StaleRevision("Supply the hash of the final review to approve it")
        extra["approval"] = _approve(db, row, turn.body.expected_revision, turn.body.snapshot_hash)
        reply = completion_clip(row.locale)["text"]
    elif action == "review" or (plan.context.get("phase") == "AWAIT_REVIEW"
                                and (changed or previous_phase != "AWAIT_REVIEW")):
        action = "review"
        snap = prepare_review(db, row.session_id, row.revision)
        review = review_result(snap.revision, snap.snapshot_hash, snap.payload,
                               review_summary(snap.payload, generated=row.status == ApplicationStatus.DRAFT_GENERATED))
        reply = review["display_text"]
        extra.update(snapshot_hash=snap.snapshot_hash, complete=review["complete"])
    else:
        row.pending_context = plan.context
    return action, reply, changed, extra


def voice_turn(secret: str, turn: IncomingTurn) -> dict:
    digest = turn.fingerprint()
    with SessionLocal.begin() as db:
        row, previous = _checked_turn(db, secret, turn, digest)
        if previous is not None:
            return previous
        identity, observed_at = row.session_id, row.updated_at
        fields, context, locale = row.fields, row.pending_context, row.locale
        input_locale = recognition_locale(locale, context)
        workflow = load_workflow(row.service_id, row.jurisdiction_id)
        recording = turn.audio is not None
        key = (identity, turn.body.turn_id)
        recognized = None
        if recording:
            receipt = db.get(VoiceTurn, key)
            if receipt is None:
                if (not turn.body.sample_id and providers.stt_path(input_locale).startswith("sarvam/")
                        and not row.consents.get("external_voice", {}).get("choice")):
                    raise providers.ConsentRequired("Permission is required before sending microphone audio to Sarvam.")
                db.add(VoiceTurn(session_id=identity, turn_id=turn.body.turn_id, payload_hash=digest,
                                 response_json={"recognition_stage": "started"}))
            else:
                recognized = receipt.response_json

    # No transaction or session lock survives a call to a provider.
    text = turn.body.text
    if recording:
        if recognized is None:
            recognized = _recognize(turn, input_locale, key, digest, observed_at.isoformat())
        if recognized["observed_at"] != observed_at.isoformat():
            raise StaleRevision("The question changed while this recording was being processed.")
        text = recognized["text"]
    outcome, speech_locale, llm_path = _interpret(
        workflow, fields, context, locale, text, recording, recognized["detected"] if recording else None,
    )

    with SessionLocal.begin() as db:
        row, previous = _checked_turn(db, secret, turn, digest)
        if previous is not None:
            return previous
        if row.session_id != identity or row.updated_at != observed_at:
            raise StaleRevision("The pending question changed. Read the current session before retrying.")
        if isinstance(outcome, RuleAnswer):
            # The receipt is replayable. Guidance cannot enter the application mutation path.
            action, reply, changed = "rule_answer", outcome.text, {}
            extra = {"knowledge": outcome.model_dump(mode="json")}
            if (row.status == ApplicationStatus.READY_FOR_REVIEW and context.get("phase") == "REVIEW"
                    and context.get("awaiting_confirmation") == "final_approval"):
                reply += " " + approval_question(locale)
            elif (outcome.status != "needs_context" and context.get("phase") == "COLLECT"
                  and context.get("previous_question")):
                reply += " " + context["previous_question"]
        elif outcome.action in {"unanswered_question", "already_generated"}:
            action, reply, changed, extra = outcome.action, outcome.text, {}, {}
        else:
            action, reply, changed, extra = _apply_plan(db, row, workflow, outcome, turn)
        if action == "approve":
            row.pending_context = {**row.pending_context, "completion_turn_id": str(turn.body.turn_id)}
        spoken = tts_text(reply, speech_locale)
        output_path = providers.tts_path(speech_locale)
        if action == "approve" or (action == "repeat" and context.get("phase") == "COMPLETED"
                                   and row.status == ApplicationStatus.DRAFT_GENERATED):
            output_path = completion_clip(speech_locale)["tts_path"]
        elif action == "already_generated":
            output_path = "unavailable"
        stored = {"transcript": text, "system_action": action, "changed_fields": changed,
                  "revision": row.revision, "display_text": reply, "tts_text": spoken,
                  "locale": row.locale, "has_audio": output_path != "unavailable",
                  "speech_meta": {"stt_path": recognized["path"] if recording else "text",
                                  "tts_path": output_path, "llm_path": llm_path, "speech_locale": speech_locale}, **extra}
        if recording:
            db.get(VoiceTurn, key).response_json = stored
        else:
            db.add(VoiceTurn(session_id=row.session_id, turn_id=turn.body.turn_id, payload_hash=digest, response_json=stored))
        db.flush()
        return _present(db, row, turn.body.turn_id, stored)


def speech(secret: str, turn_id: UUID) -> tuple[bytes, str]:
    with SessionLocal() as db:
        row = _citizen(db, secret)
        turn = db.get(VoiceTurn, (row.session_id, turn_id))
        if turn is None or not turn.response_json.get("has_audio"):
            raise MissingResource
        text = turn.response_json["tts_text"]
        locale = turn.response_json.get("speech_meta", {}).get("speech_locale") or turn.response_json["locale"]
        receipt = turn.response_json
        if receipt.get("speech_meta", {}).get("tts_path", "").startswith("bundled/"):
            if row.status != ApplicationStatus.DRAFT_GENERATED or row.revision != receipt["revision"]:
                raise MissingResource
            require_current_review(db, row)
            return completion_audio(locale), receipt["speech_meta"]["tts_path"]
    path = providers.tts_path(locale)
    encoded = providers.synthesize(text, locale)
    if not encoded:
        raise providers.SpeechUnavailable("Audio is temporarily unavailable; the text reply is available")
    try:
        audio = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise providers.SpeechUnavailable("Invalid speech service response") from None
    # Deletion or expiry may have occurred while speech was synthesized.
    with SessionLocal() as db:
        _citizen(db, secret)
    return audio, path
