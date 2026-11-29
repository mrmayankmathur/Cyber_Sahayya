from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.models import Approval, DemoSession, DraftArtifact, ReviewSnapshot, VoiceTurn


def new_session(db):
    return db.scalar(
        insert(DemoSession)
        .values(
            token_hash=sha256(uuid4().bytes).digest(),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        .returning(DemoSession.session_id)
    )


def snapshot(db, session_id, revision, snapshot_hash):
    db.execute(insert(ReviewSnapshot).values(
        session_id=session_id, revision=revision, snapshot_hash=snapshot_hash,
        payload={"fields": {}, "locale": "hi-IN", "checklist": [], "config_hash": "synthetic"},
    ))


def approval(session_id, revision, snapshot_hash):
    return insert(Approval).values(
        session_id=session_id, revision=revision, snapshot_hash=snapshot_hash,
    )


def turn(session_id, turn_id):
    return insert(VoiceTurn).values(
        session_id=session_id, turn_id=turn_id, payload_hash="synthetic",
        response_json={"outcome": "income_recorded"},
    )


def artifact(approval_id, kind, pdf_bytes):
    return insert(DraftArtifact).values(
        approval_id=approval_id, kind=kind, pdf_bytes=pdf_bytes,
    )


def assert_integrity_error(db, statement, sqlstate):
    with pytest.raises(IntegrityError) as error, db.begin_nested():
        db.execute(statement)
    assert error.value.orig.sqlstate == sqlstate


def test_session_defaults_and_timestamp_on_sql_update(db):
    session_id = new_session(db)
    row = db.execute(select(DemoSession).where(DemoSession.session_id == session_id)).one()
    assert row.status == 1 and row.revision == 0
    assert row.fields == row.pending_context == row.consents == {}
    assert row.locale is None
    changed_at = db.scalar(
        update(DemoSession).where(DemoSession.session_id == session_id)
        .values(locale="hi-IN").returning(DemoSession.updated_at)
    )
    assert changed_at > row.updated_at
    assert_integrity_error(db, update(DemoSession).where(
        DemoSession.session_id == session_id,
    ).values(status=5), "23514")
    assert_integrity_error(db, update(DemoSession).where(
        DemoSession.session_id == session_id,
    ).values(revision=-1), "23514")


def test_approval_binds_session_revision_and_hash(db):
    first, second = new_session(db), new_session(db)
    snapshot(db, first, 0, "first-v0")
    snapshot(db, first, 1, "first-v1")
    snapshot(db, second, 0, "second-v0")
    # Existing session and revision, hash belongs to the other citizen.
    assert_integrity_error(db, approval(second, 0, "first-v0"), "23503")
    # Hash exists in this session but belongs to a different revision.
    assert_integrity_error(db, approval(first, 1, "first-v0"), "23503")
    assert_integrity_error(db, approval(first, 1, "unknown"), "23503")
    db.execute(approval(first, 1, "first-v1"))
    assert_integrity_error(db, approval(first, 1, "first-v1"), "23505")


def test_turn_retry_key_is_unique_within_a_session(db):
    first, second = new_session(db), new_session(db)
    shared_turn_id = uuid4()
    db.execute(turn(first, shared_turn_id))
    db.execute(turn(second, shared_turn_id))
    assert_integrity_error(db, turn(first, shared_turn_id), "23505")


def test_artifact_kind_unique_per_approval(db, blank_pdf):
    session_id = new_session(db)
    snapshot(db, session_id, 0, "seen")
    approval_id = db.scalar(approval(session_id, 0, "seen").returning(Approval.approval_id))
    db.execute(artifact(approval_id, 1, blank_pdf))
    db.execute(artifact(approval_id, 2, blank_pdf))
    assert_integrity_error(db, artifact(approval_id, 2, blank_pdf), "23505")
    assert_integrity_error(db, artifact(approval_id, 3, blank_pdf), "23514")


def test_review_and_approval_are_append_only(db):
    session_id = new_session(db)
    snapshot(db, session_id, 0, "seen")
    db.execute(approval(session_id, 0, "seen"))
    for model in (Approval, ReviewSnapshot):
        where = model.session_id == session_id
        for statement in (
            update(model).where(where).values(created_at=func.clock_timestamp()),
            delete(model).where(where),
        ):
            assert_integrity_error(db, statement, "23514")


def test_purging_session_removes_only_its_private_graph(db, blank_pdf):
    first, second = new_session(db), new_session(db)
    approvals = []
    for session_id in (first, second):
        db.execute(turn(session_id, uuid4()))
        snapshot(db, session_id, 0, "seen")
        approval_id = db.scalar(approval(session_id, 0, "seen").returning(Approval.approval_id))
        approvals.append(approval_id)
        for kind in (1, 2):
            db.execute(artifact(approval_id, kind, blank_pdf))
    db.execute(delete(DemoSession).where(DemoSession.session_id == first))
    for model in (DemoSession, VoiceTurn, ReviewSnapshot, Approval):
        assert db.scalars(
            select(model.session_id).where(model.session_id.in_((first, second)))
        ).all() == [second]
    assert db.execute(
        select(DraftArtifact.approval_id, DraftArtifact.kind)
        .where(DraftArtifact.approval_id.in_(approvals)).order_by(DraftArtifact.kind)
    ).all() == [(approvals[1], 1), (approvals[1], 2)]
