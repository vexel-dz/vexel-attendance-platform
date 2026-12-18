"""SSO settings storage

Revision ID: 0013_app_settings
Revises: 0012_rbac_scope
Create Date: 2026-12-18
"""
from alembic import op

revision = "0013_app_settings"
down_revision = "0012_rbac_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key VARCHAR(60) PRIMARY KEY,
            value TEXT NOT NULL DEFAULT ''
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app_settings")
