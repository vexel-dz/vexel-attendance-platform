"""device keys

Revision ID: 0009_device_keys
Revises: 0008_notifications
Create Date: 2026-12-17
"""
from alembic import op

revision = "0009_device_keys"
down_revision = "0008_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS device_keys (
            id SERIAL PRIMARY KEY,
            name VARCHAR(50) NOT NULL,
            key_hash VARCHAR(64) NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP NOT NULL DEFAULT now(),
            last_seen TIMESTAMP
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_device_keys_key_hash ON device_keys (key_hash)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS device_keys")
