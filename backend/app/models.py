from datetime import datetime
from enum import IntEnum
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class ApplicationStatus(IntEnum):
    DRAFT = 1
    READY_FOR_REVIEW = 2
    USER_APPROVED = 3
    DRAFT_GENERATED = 4


class ArtifactKind(IntEnum):
    FILLED_APPLICATION = 1
    DEMO_SLIP = 2


class _SmallIntEnum(sa.TypeDecorator):
    """Store an integer and return the corresponding Python enum on read."""

    impl = sa.SmallInteger
    cache_ok = True

    def __init__(self, enum_type: type[IntEnum]):
        super().__init__()
        self.enum_type = enum_type

    def process_bind_param(self, value: int | None, dialect: Dialect) -> int | None:
        return None if value is None else int(value)

    def process_result_value(self, value: int | None, dialect: Dialect) -> IntEnum | None:
        return None if value is None else self.enum_type(value)


class Base(DeclarativeBase):
    pass


class _CreatedAt:
    created_at: Mapped[datetime] = mapped_column(
        pg.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")
    )


class DemoSession(_CreatedAt, Base):
    __tablename__ = "demo_session"
    __table_args__ = (
        sa.PrimaryKeyConstraint("session_id", name="pk_demo_session"),
        sa.UniqueConstraint("token_hash", name="uq_demo_session_token_hash"),
        sa.CheckConstraint("status IN (1, 2, 3, 4)", name="ck_demo_session_status"),
        sa.CheckConstraint("revision >= 0", name="ck_demo_session_revision"),
        sa.Index("ix_demo_session_expires_at", "expires_at"),
    )

    session_id: Mapped[UUID] = mapped_column(
        pg.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()")
    )
    token_hash: Mapped[bytes] = mapped_column(pg.BYTEA)
    locale: Mapped[str | None] = mapped_column(sa.Text)
    service_id: Mapped[str | None] = mapped_column(sa.Text)
    jurisdiction_id: Mapped[str | None] = mapped_column(sa.Text)
    config_hash: Mapped[str | None] = mapped_column(sa.Text)
    status: Mapped[ApplicationStatus] = mapped_column(
        _SmallIntEnum(ApplicationStatus), server_default=sa.text("1")
    )
    revision: Mapped[int] = mapped_column(sa.Integer, server_default=sa.text("0"))
    fields: Mapped[dict[str, Any]] = mapped_column(
        pg.JSONB, server_default=sa.text("'{}'::jsonb")
    )
    pending_context: Mapped[dict[str, Any]] = mapped_column(
        pg.JSONB, server_default=sa.text("'{}'::jsonb")
    )
    consents: Mapped[dict[str, Any]] = mapped_column(
        pg.JSONB, server_default=sa.text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(
        pg.TIMESTAMP(timezone=True), server_default=sa.text("now() + interval '2 hours'")
    )
    updated_at: Mapped[datetime] = mapped_column(
        pg.TIMESTAMP(timezone=True), server_default=sa.text("now()"),
        server_onupdate=sa.FetchedValue(),
    )


class VoiceTurn(_CreatedAt, Base):
    __tablename__ = "voice_turn"
    __table_args__ = (
        sa.PrimaryKeyConstraint("session_id", "turn_id", name="pk_voice_turn"),
    )

    session_id: Mapped[UUID] = mapped_column(
        pg.UUID(as_uuid=True),
        sa.ForeignKey("demo_session.session_id", ondelete="CASCADE", name="fk_voice_turn_session"),
    )
    turn_id: Mapped[UUID] = mapped_column(pg.UUID(as_uuid=True))
    payload_hash: Mapped[str] = mapped_column(sa.Text)
    response_json: Mapped[dict[str, Any]] = mapped_column(pg.JSONB)


class ReviewSnapshot(_CreatedAt, Base):
    __tablename__ = "review_snapshot"
    __table_args__ = (
        sa.PrimaryKeyConstraint("session_id", "revision", name="pk_review_snapshot"),
        sa.UniqueConstraint(
            "session_id", "revision", "snapshot_hash", name="uq_review_snapshot_identity"
        ),
        sa.CheckConstraint("revision >= 0", name="ck_review_snapshot_revision"),
    )

    session_id: Mapped[UUID] = mapped_column(
        pg.UUID(as_uuid=True),
        sa.ForeignKey("demo_session.session_id", ondelete="CASCADE", name="fk_review_snapshot_session"),
    )
    revision: Mapped[int] = mapped_column(sa.Integer)
    snapshot_hash: Mapped[str] = mapped_column(sa.Text)
    payload: Mapped[dict[str, Any]] = mapped_column(pg.JSONB)


class Approval(_CreatedAt, Base):
    __tablename__ = "approval"
    __table_args__ = (
        sa.PrimaryKeyConstraint("approval_id", name="pk_approval"),
        sa.UniqueConstraint("session_id", "revision", name="uq_approval_session_revision"),
        sa.ForeignKeyConstraint(
            ["session_id", "revision", "snapshot_hash"],
            ["review_snapshot.session_id", "review_snapshot.revision", "review_snapshot.snapshot_hash"],
            name="fk_approval_review_snapshot",
            ondelete="CASCADE",
        ),
    )

    approval_id: Mapped[UUID] = mapped_column(
        pg.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(pg.UUID(as_uuid=True))
    revision: Mapped[int] = mapped_column(sa.Integer)
    snapshot_hash: Mapped[str] = mapped_column(sa.Text)


class DraftArtifact(_CreatedAt, Base):
    __tablename__ = "draft_artifact"
    __table_args__ = (
        sa.PrimaryKeyConstraint("approval_id", "kind", name="pk_draft_artifact"),
        sa.CheckConstraint("kind IN (1, 2)", name="ck_draft_artifact_kind"),
    )

    approval_id: Mapped[UUID] = mapped_column(
        pg.UUID(as_uuid=True),
        sa.ForeignKey("approval.approval_id", ondelete="CASCADE", name="fk_draft_artifact_approval"),
    )
    kind: Mapped[ArtifactKind] = mapped_column(_SmallIntEnum(ArtifactKind))
    pdf_bytes: Mapped[bytes] = mapped_column(pg.BYTEA)
