"""static IP / device binding per employee

Revision ID: 0007_allowed_ip
Revises: 0006_webauthn
Create Date: 2026-12-16
"""
from alembic import op

revision = "0007_allowed_ip"
down_revision = "0006_webauthn"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS allowed_ip VARCHAR(45)")


def downgrade() -> None:
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS allowed_ip")
