"""Add user accounts and owner columns without removing existing records.

Revision ID: 0001_accounts
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

from backend.app.core.database import Base
from backend.app.models.project import Project, User, Workbook

revision = "0001_accounts"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" not in inspector.get_table_names():
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(length=320), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    inspector = inspect(bind)
    for table_name in ("projects", "workbooks"):
        if table_name in inspector.get_table_names():
            columns = {column["name"] for column in inspector.get_columns(table_name)}
            if "owner_id" not in columns:
                with op.batch_alter_table(table_name) as batch:
                    batch.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
                    batch.create_foreign_key(
                        f"fk_{table_name}_owner_id_users",
                        "users",
                        ["owner_id"],
                        ["id"],
                    )

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    raise RuntimeError(
        "This migration adds account ownership. Restore a verified backup and perform an explicit data migration to downgrade.",
    )
