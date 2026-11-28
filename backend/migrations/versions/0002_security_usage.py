"""Add MFA, sessions, distributed limits, AI usage, and audit events.

Revision ID: 0002_security_usage
Revises: 0001_accounts
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

from backend.app.core.database import Base
from backend.app.models.project import (
    AIUsage,
    AuditEvent,
    LoginRateLimit,
    Project,
    User,
    UserSession,
    Workbook,
)

revision = "0002_security_usage"
down_revision = "0001_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("users")}
        with op.batch_alter_table("users") as batch:
            if "totp_enabled" not in columns:
                batch.add_column(sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
            if "totp_secret_encrypted" not in columns:
                batch.add_column(sa.Column("totp_secret_encrypted", sa.Text(), nullable=True))
            if "totp_pending_secret_encrypted" not in columns:
                batch.add_column(sa.Column("totp_pending_secret_encrypted", sa.Text(), nullable=True))

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    raise RuntimeError(
        "This migration adds security and usage records. Restore a verified backup and perform an explicit data migration to downgrade.",
    )
