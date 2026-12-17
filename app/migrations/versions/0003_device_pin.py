"""ZKTeco device PIN on employees

Revision ID: 0003_device_pin
Revises: 0002_device_events
Create Date: 2026-12-16
"""
from alembic import op

revision = "0003_device_pin"
down_revision = "0002_device_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS device_pin VARCHAR(20)")


def downgrade() -> None:
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS device_pin")
