"""shifts and overtime approval

Idempotent on purpose: on a fresh install `create_all` may have created these
objects already, so every statement uses IF NOT EXISTS.

Revision ID: 0001_shifts_overtime
Revises:
Create Date: 2026-12-16
"""
from alembic import op

revision = "0001_shifts_overtime"
down_revision = "0000_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shifts (
            id SERIAL PRIMARY KEY,
            name VARCHAR(50) NOT NULL UNIQUE,
            start_time TIME NOT NULL,
            end_time TIME NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        )
        """
    )
    op.execute(
        "ALTER TABLE employees ADD COLUMN IF NOT EXISTS shift_id INTEGER REFERENCES shifts(id)"
    )
    op.execute(
        "ALTER TABLE attendance ADD COLUMN IF NOT EXISTS overtime_status VARCHAR(10) NOT NULL DEFAULT 'pending'"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE attendance DROP COLUMN IF EXISTS overtime_status")
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS shift_id")
    op.execute("DROP TABLE IF EXISTS shifts")
