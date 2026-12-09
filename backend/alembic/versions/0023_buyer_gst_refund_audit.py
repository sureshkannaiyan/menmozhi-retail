"""Add buyer GST details and full refund audit metadata.

Revision ID: 0023_buyer_gst_refund_audit
Revises: 0022_user_account_soft_delete
"""
from alembic import op
import sqlalchemy as sa

revision = "0023_buyer_gst_refund_audit"
down_revision = "0022_user_account_soft_delete"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("retail_orders", sa.Column("buyer_gst_requested", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("retail_orders", sa.Column("buyer_gstin", sa.String(length=15), nullable=True))
    op.add_column("retail_orders", sa.Column("buyer_gst_name", sa.String(length=160), nullable=True))
    op.alter_column("retail_orders", "buyer_gst_requested", server_default=None)

    op.add_column("retail_refunds", sa.Column("refund_method", sa.String(length=20), nullable=False, server_default="gateway"))
    op.add_column("retail_refunds", sa.Column("reference", sa.String(length=120), nullable=True))
    op.add_column("retail_refunds", sa.Column("actor_user_id", sa.String(length=36), nullable=True))
    op.add_column("retail_refunds", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("retail_refunds", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_retail_refunds_status", "retail_refunds", ["status"])
    op.create_index("ix_retail_refunds_actor_user_id", "retail_refunds", ["actor_user_id"])
    op.create_index("ix_retail_refunds_created_at", "retail_refunds", ["created_at"])
    op.create_foreign_key(
        "fk_retail_refunds_actor_user_id_users",
        "retail_refunds", "users", ["actor_user_id"], ["id"], ondelete="SET NULL"
    )
    op.execute("UPDATE retail_refunds SET updated_at = created_at WHERE updated_at IS NULL")
    op.alter_column("retail_refunds", "updated_at", nullable=False)


def downgrade():
    op.drop_constraint("fk_retail_refunds_actor_user_id_users", "retail_refunds", type_="foreignkey")
    op.drop_index("ix_retail_refunds_created_at", table_name="retail_refunds")
    op.drop_index("ix_retail_refunds_actor_user_id", table_name="retail_refunds")
    op.drop_index("ix_retail_refunds_status", table_name="retail_refunds")
    op.drop_column("retail_refunds", "updated_at")
    op.drop_column("retail_refunds", "processed_at")
    op.drop_column("retail_refunds", "actor_user_id")
    op.drop_column("retail_refunds", "reference")
    op.drop_column("retail_refunds", "refund_method")
    op.drop_column("retail_orders", "buyer_gst_name")
    op.drop_column("retail_orders", "buyer_gstin")
    op.drop_column("retail_orders", "buyer_gst_requested")
