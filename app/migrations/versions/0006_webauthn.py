"""webauthn credentials (fingerprint / passkeys)

Revision ID: 0006_webauthn
Revises: 0005_face_samples
Create Date: 2026-12-16
"""
from alembic import op

revision = "0006_webauthn"
down_revision = "0005_face_samples"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS webauthn_credentials (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            credential_id TEXT NOT NULL,
            public_key TEXT NOT NULL,
            sign_count INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_webauthn_credentials_user_id ON webauthn_credentials (user_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS webauthn_credentials")
