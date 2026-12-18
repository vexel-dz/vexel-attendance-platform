"""ERP sync outbox

Revision ID: 0014_erp_outbox
Revises: 0013_app_settings
Create Date: 2026-12-18
"""
from alembic import op

revision = "0014_erp_outbox"
down_revision = "0013_app_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS erp_sync_outbox (
            id SERIAL PRIMARY KEY,
            event VARCHAR(30) NOT NULL,
            payload TEXT NOT NULL,
            status VARCHAR(10) NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error VARCHAR(400),
            next_attempt_at TIMESTAMP NOT NULL DEFAULT now(),
            sent_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_erp_outbox_status ON erp_sync_outbox (status, next_attempt_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS erp_sync_outbox")
