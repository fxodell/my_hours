"""add_sign_in_security

Revision ID: k6l7m8n9o0p1
Revises: j5k6l7m8n9o0
Create Date: 2026-12-14 00:00:00.000000

Sign-in hardening (ADR-013):
- employees.token_version: bumped on password change/reset and 2FA reset to sign the user out everywhere.
- employees.failed_login_count / locked_until: lock an account for 15 minutes after 5 failed sign-ins.
- employees.totp_*: two-factor sign-in with an authenticator app (secret stored encrypted) and backup codes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "k6l7m8n9o0p1"
down_revision: Union[str, None] = "j5k6l7m8n9o0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("employees", sa.Column("token_version", sa.Integer(), server_default="0", nullable=False))
    op.add_column("employees", sa.Column("failed_login_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("employees", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("employees", sa.Column("totp_enabled", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("employees", sa.Column("totp_secret_enc", sa.String(length=255), nullable=True))
    op.add_column("employees", sa.Column("totp_last_step", sa.Integer(), nullable=True))
    op.add_column("employees", sa.Column("totp_backup_codes", sa.JSON(), nullable=True))


def downgrade() -> None:
    for col in ("totp_backup_codes", "totp_last_step", "totp_secret_enc", "totp_enabled",
                "locked_until", "failed_login_count", "token_version"):
        op.drop_column("employees", col)
