from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApplicationStatus, ArtifactKind, DemoSession, DraftArtifact, VoiceTurn
from app.registry import load_workflow


def test_unpinned_turn_retry_and_consent_update(db):
    from app.storage import Consent, TurnUpdate, create_session, record_turn

    with Session(db) as orm:
        session, _ = create_session(orm)
        turn_id = uuid4()
        welcome = TurnUpdate(
            expected_revision=0,
            pending_context={"phase": "choose_language", "previous_question": "Bhasha chunein.",
                             "awaiting_confirmation": "locale"},
            reply_text="Bhasha chunein.",
        )
        request = b"synthetic-private-input-bytes"
        expected = {"reply_text": welcome.reply_text, "locale": None, "revision": 0}
        assert record_turn(orm, session.session_id, turn_id, request, welcome) == expected
        orm.expire_all()
        stored = orm.get(VoiceTurn, (session.session_id, turn_id))
        assert stored.payload_hash == sha256(request).hexdigest()
        assert stored.response_json == expected
        assert session.pending_context == welcome.pending_context.model_dump()
        assert session.locale is None and session.revision == 0
        assert session.fields == session.consents == {}
        with pytest.raises(ValueError, match="different input"):
            record_turn(orm, session.session_id, turn_id, b"changed synthetic bytes", welcome)
        assert record_turn(orm, session.session_id, turn_id, request, welcome) == expected

        pinned = welcome.model_copy(update={"locale": "hi-IN"})
        record_turn(orm, session.session_id, uuid4(), b"synthetic Hindi selection", pinned)
        assert session.locale == "hi-IN" and session.revision == 1
        consent = Consent(
            purpose="Synthetic draft preparation", choice=False, version="demo.v1",
            timestamp=datetime.now(UTC),
        )
        next_turn = TurnUpdate(
            expected_revision=1, consents={"draft_preparation": consent},
            pending_context={"phase": "consent_answered", "previous_question": "Sahmati hai?",
                             "awaiting_confirmation": None},
            reply_text="Aapki choice darj hai.",
        )
        outcome = record_turn(orm, session.session_id, uuid4(), b"synthetic choice", next_turn)
        assert outcome == {"reply_text": next_turn.reply_text, "locale": "hi-IN", "revision": 1}
        assert session.revision == 1 and session.fields == {}
        assert session.pending_context == next_turn.pending_context.model_dump()
        assert session.consents == {"draft_preparation": consent.model_dump(mode="json")}


def test_correction_replay_and_new_approval(db, blank_pdf, monkeypatch):
    from app.review import approve_review, prepare_review, store_pdfs
    from app.storage import StaleRevision, TurnUpdate, record_turn

    workflow = load_workflow("income_certificate", "delhi.north.burari")
    with Session(db) as orm:
        session = DemoSession(
            token_hash=sha256(uuid4().bytes).digest(),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            service_id=workflow.service_id,
            jurisdiction_id=workflow.jurisdiction_id,
            config_hash=workflow.config_hash,
        )
        orm.add(session)
        orm.flush()
        fields = {
            "service": {"type": "text", "value": "income_certificate", "confirmed": True},
            "jurisdiction": {"type": "text", "value": "delhi.north.burari", "confirmed": True},
            "applicant_name": {"type": "text", "value": "Asha Udaharan", "confirmed": True},
            "purpose": {"type": "text", "value": "Scholarship", "confirmed": True},
            "address": {"type": "text", "value": "Gali 5, Burari, Delhi", "confirmed": True},
            "income_owner": {"type": "text", "value": "Self", "confirmed": True},
            "occupation": {"type": "text", "value": "silai", "confirmed": True},
            "last_month_income_inr": {"type": "integer", "value": 15_000, "confirmed": True},
            "income_period": {"type": "text", "value": "Last month", "confirmed": True},
            "income_frequency": {"type": "text", "value": "Monthly", "confirmed": True},
            "annual_family_income_inr": {"type": "integer", "value": 120_000, "confirmed": True},
            "document_availability": {"type": "text", "value": "UNKNOWN", "confirmed": True},
        }
        update = TurnUpdate(
            expected_revision=0, locale="hi-IN", fields=fields,
            pending_context={"phase": "review", "previous_question": "Rakam sahi hai?",
                             "awaiting_confirmation": None},
            reply_text="Pichhle mahine ki kamai ₹15,000 darj hai.",
        )
        session_id = session.session_id
        turn_id = uuid4()
        outcome = record_turn(orm, session_id, turn_id, b"synthetic: initial", update)
        assert session.revision == 1
        first = prepare_review(orm, session_id, session.revision)
        approved = approve_review(orm, session_id, first.revision, first.snapshot_hash)
        assert session.revision == 1 and session.status == ApplicationStatus.USER_APPROVED
        assert prepare_review(orm, session_id, 1) is first
        assert approve_review(orm, session_id, 1, first.snapshot_hash) is approved
        savepoint = orm.begin_nested()
        store_pdfs(orm, session_id, approved.approval_id,
                   filled_application=blank_pdf, demo_slip=blank_pdf)
        savepoint.rollback()
        assert not orm.scalars(
            select(DraftArtifact).where(DraftArtifact.approval_id == approved.approval_id)
        ).all()
        assert session.status == ApplicationStatus.USER_APPROVED
        store_pdfs(orm, session_id, approved.approval_id,
                   filled_application=blank_pdf, demo_slip=blank_pdf)
        assert session.revision == 1 and session.status == ApplicationStatus.DRAFT_GENERATED

        correction = TurnUpdate(
            expected_revision=1, locale="hi-IN",
            fields={"last_month_income_inr": {"type": "integer", "value": 12_000, "confirmed": True}},
            pending_context=update.pending_context,
            reply_text="Pichhle mahine ki kamai sudhaarkar ₹12,000 ki gayi.",
        )
        record_turn(orm, session_id, uuid4(), b"synthetic: correction", correction)
        assert session.status == ApplicationStatus.DRAFT
        assert record_turn(orm, session_id, turn_id, b"synthetic: initial", update) == outcome
        assert session.revision == 2 and session.fields["last_month_income_inr"]["value"] == 12_000
        assert first.payload["fields"]["last_month_income_inr"]["value"] == 15_000
        with pytest.raises(StaleRevision):
            store_pdfs(orm, session_id, approved.approval_id,
                       filled_application=blank_pdf, demo_slip=blank_pdf)

        revised = prepare_review(orm, session_id, 2)
        assert revised.payload["fields"] == session.fields
        assert revised.snapshot_hash != first.snapshot_hash
        assert revised.payload["source_version"] == workflow.source_version
        assert revised.payload["config_hash"] == workflow.config_hash
        with pytest.raises(StaleRevision):
            approve_review(orm, session_id, first.revision, first.snapshot_hash)
        new_approval = approve_review(orm, session_id, revised.revision, revised.snapshot_hash)
        assert new_approval.approval_id != approved.approval_id
        store_pdfs(orm, session_id, new_approval.approval_id,
                   filled_application=blank_pdf, demo_slip=blank_pdf + b"\n")
        assert session.revision == revised.revision == 2
        artifacts = orm.execute(
            select(DraftArtifact.kind, DraftArtifact.pdf_bytes)
            .where(DraftArtifact.approval_id == new_approval.approval_id)
        ).all()
        assert dict(artifacts) == {
            ArtifactKind.FILLED_APPLICATION: blank_pdf,
            ArtifactKind.DEMO_SLIP: blank_pdf + b"\n",
        }
        # A checklist/source release changes the review even when citizen fields stay fixed.
        changed = workflow.model_copy(update={"source_version": "revised-synthetic-source"})
        monkeypatch.setattr("app.review.load_workflow", lambda *_args: changed)
        with pytest.raises(StaleRevision):
            approve_review(orm, session_id, 2, revised.snapshot_hash)
        with pytest.raises(StaleRevision):
            store_pdfs(orm, session_id, new_approval.approval_id,
                       filled_application=blank_pdf, demo_slip=blank_pdf + b"\n")
        assert prepare_review(orm, session_id, 2).revision == 3


def test_expiry_purge_selects_only_expired_sessions(db):
    from app.storage import purge_expired

    now = datetime.now(UTC)
    with Session(db) as orm:
        expired, active = [
            DemoSession(token_hash=sha256(uuid4().bytes).digest(), expires_at=now + offset)
            for offset in (timedelta(hours=-1), timedelta(hours=1))
        ]
        orm.add_all((expired, active))
        orm.flush()
        expired_id, active_id = expired.session_id, active.session_id
        turn_id = uuid4()
        orm.add(VoiceTurn(session_id=expired_id, turn_id=turn_id,
                          payload_hash="synthetic", response_json={"reply_text": "Synthetic."}))
        orm.flush()
        assert purge_expired(orm) == 1
        assert orm.scalar(select(DemoSession.session_id).where(DemoSession.session_id == expired_id)) is None
        assert orm.scalar(select(VoiceTurn.turn_id).where(VoiceTurn.session_id == expired_id)) is None
        assert orm.scalar(select(DemoSession.session_id).where(DemoSession.session_id == active_id)) == active_id
