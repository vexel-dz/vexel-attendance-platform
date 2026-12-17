"""shift rotation

Revision ID: 0010_shift_rotation
Revises: 0009_device_keys
Create Date: 2026-12-17
"""
from alembic import op

revision = "0010_shift_rotation"
down_revision = "0009_device_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shift_assignments (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            shift_id INTEGER NOT NULL REFERENCES shifts(id),
            date_from DATE NOT NULL,
            date_to DATE,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shift_assignments_employee_id ON shift_assignments (employee_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS shift_assignments")
