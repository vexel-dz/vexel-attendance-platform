"""face samples (numeric histograms only)

Revision ID: 0005_face_samples
Revises: 0004_multi_sessions
Create Date: 2026-12-16
"""
from alembic import op

revision = "0005_face_samples"
down_revision = "0004_multi_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS face_samples (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            vector TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_face_samples_employee_id ON face_samples (employee_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS face_samples")
