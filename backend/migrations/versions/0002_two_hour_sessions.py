"""Use a two-hour retention window for temporary citizen data."""

import sqlalchemy as sa
from alembic import op

revision = "0002_two_hour_sessions"
down_revision = "0001_private_application"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("demo_session", "expires_at", server_default=sa.text("now() + interval '2 hours'"))
    # Apply the same retention policy to existing drafts without extending a shorter expiry.
    op.execute("""
        UPDATE demo_session SET expires_at = created_at + interval '2 hours'
        WHERE expires_at > created_at + interval '2 hours'
    """)


def downgrade() -> None:
    op.alter_column("demo_session", "expires_at", server_default=None)
    # Rolling code back cannot reinstate a past permission to retain already-expired data.
