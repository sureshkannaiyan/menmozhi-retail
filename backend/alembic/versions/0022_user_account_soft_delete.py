"""Add reversible soft-delete metadata to user accounts.

Revision ID: 0022_user_account_soft_delete
Revises: 0021_admin_product_auto_publish
"""
from alembic import op
import sqlalchemy as sa

revision = "0022_user_account_soft_delete"
down_revision = "0021_admin_product_auto_publish"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("deleted_by", sa.String(length=36), nullable=True))
    op.add_column("users", sa.Column("is_active_before_delete", sa.Boolean(), nullable=True))
    op.create_index("ix_users_deleted_at", "users", ["deleted_at"])
    op.create_foreign_key(
        "fk_users_deleted_by_users",
        "users",
        "users",
        ["deleted_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_users_deleted_by_users", "users", type_="foreignkey")
    op.drop_index("ix_users_deleted_at", table_name="users")
    op.drop_column("users", "is_active_before_delete")
    op.drop_column("users", "deleted_by")
    op.drop_column("users", "deleted_at")
