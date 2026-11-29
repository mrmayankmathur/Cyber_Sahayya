"""Load the two local synthetic sessions with python -m app.seed."""

from datetime import UTC, datetime
from uuid import UUID

import yaml
from pydantic import TypeAdapter
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.database import SessionLocal
from app.models import DemoSession, VoiceTurn
from app.registry import FIXTURE_DIR, load_workflow
from app.storage import Consent, FieldValue, PendingContext, SESSION_TTL, TurnOutcome, hash_secret
from app.turn_input import IncomingTurn, TurnInput


def _seed_turns(db, scenario, fields, session_id, token_hash, *, created):
    turns = scenario["recorded_turns"]
    if not turns:
        return
    if not created:
        # A coincidentally matching session UUID never grants ownership of an existing turn.
        owned = db.scalar(select(DemoSession.session_id).where(
            DemoSession.session_id == session_id, DemoSession.token_hash == token_hash,
        ).with_for_update())
        if owned is None:
            return
    for turn in turns:
        body = TurnInput(turn_id=turn["turn_id"], expected_revision=turn["expected_revision"],
                         text=turn["user_text"])
        reply = TurnOutcome.model_validate(turn["reply"])
        digest = IncomingTurn(body).fingerprint()
        outcome = {
            "transcript": body.text, "system_action": turn["system_action"],
            "changed_fields": {name: fields[name].model_dump(exclude_none=True)
                               for name in turn["changed_fields"]},
            "locale": reply.locale, "revision": reply.revision, "has_audio": False,
            "display_text": reply.reply_text, "tts_text": reply.reply_text,
        }
        if created:
            db.add(VoiceTurn(session_id=session_id, turn_id=body.turn_id,
                             payload_hash=digest, response_json=outcome))
        elif "legacy_payload_hash" in turn:
            db.execute(update(VoiceTurn).where(
                VoiceTurn.session_id == session_id, VoiceTurn.turn_id == body.turn_id,
                VoiceTurn.payload_hash == turn["legacy_payload_hash"], VoiceTurn.response_json == reply.model_dump(),
            ).values(payload_hash=digest, response_json=outcome))


def seed() -> None:
    with (FIXTURE_DIR / "sessions.v1.yaml").open(encoding="utf-8") as stream:
        fixture = yaml.safe_load(stream)
    if fixture["schema_version"] != 1 or fixture["synthetic_demo"] is not True:
        raise ValueError("Expected a version 1 synthetic demo fixture")
    workflow = load_workflow(fixture["service_id"], fixture["jurisdiction_id"])

    now = datetime.now(UTC)
    field_schema = TypeAdapter(dict[str, FieldValue])
    with SessionLocal.begin() as db:
        for scenario in fixture["sessions"]:
            session_id = UUID(scenario["session_id"])
            token_hash = hash_secret(scenario["test_secret"])
            fields = field_schema.validate_python(scenario["fields"])
            for name, field in fields.items():
                if workflow.fields.get(name) != field.type:
                    raise ValueError(f"Fixture field differs from registry: {name}")

            # Recreate expired fixtures; preserve an in-progress judge's unexpired session.
            db.execute(delete(DemoSession).where(
                DemoSession.session_id == session_id,
                DemoSession.token_hash == token_hash,
                DemoSession.expires_at <= func.now(),
            ))
            consents = {
                key: Consent(**consent, timestamp=now).model_dump(mode="json")
                for key, consent in scenario["consents"].items()
            }
            created_id = db.scalar(
                insert(DemoSession)
                .values(
                    session_id=session_id, token_hash=token_hash,
                    service_id=workflow.service_id, jurisdiction_id=workflow.jurisdiction_id,
                    config_hash=workflow.config_hash, locale=scenario["locale"],
                    fields={name: field.model_dump(exclude_none=True) for name, field in fields.items()},
                    consents=consents,
                    pending_context=PendingContext.model_validate(scenario["pending_context"]).model_dump(),
                    revision=scenario["revision"], expires_at=now + SESSION_TTL,
                )
                .on_conflict_do_nothing(index_elements=[DemoSession.session_id])
                .returning(DemoSession.session_id)
            )
            _seed_turns(db, scenario, fields, session_id, token_hash, created=created_id is not None)


if __name__ == "__main__":
    seed()
