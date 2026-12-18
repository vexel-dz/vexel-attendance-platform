"""audit hash chain

Revision ID: 0011_audit_chain
Revises: 0010_shift_rotation
Create Date: 2026-12-18
"""
from alembic import op

revision = "0011_audit_chain"
down_revision = "0010_shift_rotation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS prev_hash VARCHAR(64)")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS hash VARCHAR(64)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_audit_log_hash ON audit_log (hash)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_audit_log_hash")
    op.execute("ALTER TABLE audit_log DROP COLUMN IF EXISTS hash")
    op.execute("ALTER TABLE audit_log DROP COLUMN IF EXISTS prev_hash")
