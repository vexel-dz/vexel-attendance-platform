"""Kiosk tracking: break/on-duty columns and kiosk device tokens

Revision ID: 0015_kiosk_tracking
Revises: 0014_erp_outbox
Create Date: 2026-12-18
"""
from alembic import op

revision = "0015_kiosk_tracking"
down_revision = "0014_erp_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE attendance ADD COLUMN IF NOT EXISTS break_start TIME")
    op.execute("ALTER TABLE attendance ADD COLUMN IF NOT EXISTS break_end TIME")
    op.execute(
        "ALTER TABLE attendance ADD COLUMN IF NOT EXISTS break_seconds INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE attendance ADD COLUMN IF NOT EXISTS on_duty BOOLEAN NOT NULL DEFAULT FALSE"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS kiosk_tokens (
            id SERIAL PRIMARY KEY,
            label VARCHAR(60) NOT NULL,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            last_seen TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS kiosk_tokens")
    for column in ("break_start", "break_end", "break_seconds", "on_duty"):
        op.execute(f"ALTER TABLE attendance DROP COLUMN IF EXISTS {column}")
