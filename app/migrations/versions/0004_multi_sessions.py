"""multiple attendance sessions per day

One row per session (check-in -> check-out) instead of one row per day,
so an employee can leave for lunch or an errand and come back.

Revision ID: 0004_multi_sessions
Revises: 0003_device_pin
Create Date: 2026-12-16
"""
from alembic import op

revision = "0004_multi_sessions"
down_revision = "0003_device_pin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE attendance DROP CONSTRAINT IF EXISTS uq_attendance_employee_day")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE attendance ADD CONSTRAINT uq_attendance_employee_day UNIQUE (employee_id, work_date)"
    )
