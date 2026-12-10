"""Add per-retailer and per-staff customer Try-On quota ceilings.

Revision ID: 0024_retailer_tryon_quotas
Revises: 0023_buyer_gst_refund_audit
"""
from alembic import op
import sqlalchemy as sa

revision = "0024_retailer_tryon_quotas"
down_revision = "0023_buyer_gst_refund_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tryon_quota_settings",
        sa.Column(
            "owner_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_tryon_quota_settings_owner_user_id",
        "tryon_quota_settings",
        ["owner_user_id"],
        unique=True,
    )


def downgrade():
    op.drop_index("ix_tryon_quota_settings_owner_user_id", table_name="tryon_quota_settings")
    op.drop_column("tryon_quota_settings", "owner_user_id")
