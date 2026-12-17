"""notifications

Revision ID: 0008_notifications
Revises: 0007_allowed_ip
Create Date: 2026-12-17
"""
from alembic import op

revision = "0008_notifications"
down_revision = "0007_allowed_ip"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            at TIMESTAMP NOT NULL DEFAULT now(),
            text VARCHAR(255) NOT NULL,
            link VARCHAR(120),
            read_at TIMESTAMP
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_notifications_user_id ON notifications (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_notifications_at ON notifications (at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notifications")
