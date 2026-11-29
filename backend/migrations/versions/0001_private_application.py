"""Create temporary application storage and enforce review identity.

Revision ID: 0001_private_application
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_private_application"
down_revision = None
branch_labels = None
depends_on = None


def _created_at():
    return sa.Column(
        "created_at", pg.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.create_table(
        "demo_session",
        sa.Column("session_id", pg.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("token_hash", pg.BYTEA(), nullable=False),
        sa.Column("locale", sa.Text(), nullable=True),
        sa.Column("service_id", sa.Text(), nullable=True),
        sa.Column("jurisdiction_id", sa.Text(), nullable=True),
        sa.Column("config_hash", sa.Text(), nullable=True),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("fields", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("pending_context", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("consents", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("expires_at", pg.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("updated_at", pg.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        _created_at(),
        sa.PrimaryKeyConstraint("session_id", name="pk_demo_session"),
        sa.UniqueConstraint("token_hash", name="uq_demo_session_token_hash"),
        sa.CheckConstraint("status IN (1, 2, 3, 4)", name="ck_demo_session_status"),
        sa.CheckConstraint("revision >= 0", name="ck_demo_session_revision"),
    )
    op.create_index("ix_demo_session_expires_at", "demo_session", ["expires_at"])
    op.create_table(
        "voice_turn",
        sa.Column("session_id", pg.UUID(), nullable=False),
        sa.Column("turn_id", pg.UUID(), nullable=False),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        sa.Column("response_json", pg.JSONB(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("session_id", "turn_id", name="pk_voice_turn"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["demo_session.session_id"], name="fk_voice_turn_session", ondelete="CASCADE",
        ),
    )
    op.create_table(
        "review_snapshot",
        sa.Column("session_id", pg.UUID(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_hash", sa.Text(), nullable=False),
        sa.Column("payload", pg.JSONB(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("session_id", "revision", name="pk_review_snapshot"),
        sa.UniqueConstraint(
            "session_id", "revision", "snapshot_hash", name="uq_review_snapshot_identity"
        ),
        sa.CheckConstraint("revision >= 0", name="ck_review_snapshot_revision"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["demo_session.session_id"], name="fk_review_snapshot_session", ondelete="CASCADE",
        ),
    )
    op.create_table(
        "approval",
        sa.Column("approval_id", pg.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", pg.UUID(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_hash", sa.Text(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("approval_id", name="pk_approval"),
        sa.UniqueConstraint("session_id", "revision", name="uq_approval_session_revision"),
        sa.ForeignKeyConstraint(
            ["session_id", "revision", "snapshot_hash"],
            ["review_snapshot.session_id", "review_snapshot.revision", "review_snapshot.snapshot_hash"],
            name="fk_approval_review_snapshot",
            ondelete="CASCADE",
        ),
    )
    op.create_table(
        "draft_artifact",
        sa.Column("approval_id", pg.UUID(), nullable=False),
        sa.Column("kind", sa.SmallInteger(), nullable=False),
        sa.Column("pdf_bytes", pg.BYTEA(), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("approval_id", "kind", name="pk_draft_artifact"),
        sa.CheckConstraint("kind IN (1, 2)", name="ck_draft_artifact_kind"),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approval.approval_id"], name="fk_draft_artifact_approval", ondelete="CASCADE",
        ),
    )
    op.execute("""
        CREATE FUNCTION touch_demo_session() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.updated_at := GREATEST(clock_timestamp(), OLD.updated_at + interval '1 microsecond');
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER update_demo_session_timestamp
        BEFORE UPDATE ON demo_session
        FOR EACH ROW EXECUTE FUNCTION touch_demo_session()
    """)
    op.execute("""
        CREATE FUNCTION protect_review_record() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            -- A session purge has already deleted the parent when its FK actions run.
            IF TG_OP = 'DELETE' AND NOT EXISTS (
                SELECT 1 FROM demo_session WHERE session_id = OLD.session_id
            ) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = TG_TABLE_NAME || ' rows are append-only while the session exists';
        END;
        $$
    """)
    for table in ("review_snapshot", "approval"):
        op.execute(f"""
            CREATE TRIGGER protect_{table}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION protect_review_record()
        """)


def downgrade() -> None:
    op.drop_table("draft_artifact")
    op.drop_table("approval")
    op.drop_table("review_snapshot")
    op.drop_table("voice_turn")
    op.drop_index("ix_demo_session_expires_at", table_name="demo_session")
    op.drop_table("demo_session")
    op.execute("DROP FUNCTION protect_review_record()")
    op.execute("DROP FUNCTION touch_demo_session()")
