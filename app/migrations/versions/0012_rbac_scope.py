"""RBAC: department scoping for supervisors

Revision ID: 0012_rbac_scope
Revises: 0011_audit_chain
Create Date: 2026-12-18
"""
from alembic import op

revision = "0012_rbac_scope"
down_revision = "0011_audit_chain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS department_scope VARCHAR(100)")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS department_scope")
