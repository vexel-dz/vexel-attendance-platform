"""device events (readers, bridges)

Revision ID: 0002_device_events
Revises: 0001_shifts_overtime
Create Date: 2026-12-16
"""
from alembic import op

revision = "0002_device_events"
down_revision = "0001_shifts_overtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS device_events (
            id SERIAL PRIMARY KEY,
            at TIMESTAMP NOT NULL DEFAULT now(),
            kind VARCHAR(20) NOT NULL,
            detail VARCHAR(255),
            ip VARCHAR(45)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_device_events_at ON device_events (at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS device_events")
