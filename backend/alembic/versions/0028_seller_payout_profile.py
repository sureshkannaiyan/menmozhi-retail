"""Add encrypted seller tax and payout profile."""
from alembic import op
import sqlalchemy as sa

revision = "0028_seller_payout_profile"
down_revision = "0027_marketplace_curation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "marketplace_seller_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("legal_name", sa.String(180), nullable=True),
        sa.Column("gst_registered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("gstin", sa.String(15), nullable=True),
        sa.Column("state", sa.String(100), nullable=True),
        sa.Column("country", sa.String(100), nullable=False, server_default="India"),
        sa.Column("bank_details_enc", sa.Text(), nullable=True),
        sa.Column("bank_account_last4", sa.String(4), nullable=True),
        sa.Column("bank_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_marketplace_seller_profiles_tenant_id", "marketplace_seller_profiles", ["tenant_id"], unique=True)
    op.create_index("ix_marketplace_seller_profiles_gstin", "marketplace_seller_profiles", ["gstin"])


def downgrade():
    op.drop_index("ix_marketplace_seller_profiles_gstin", table_name="marketplace_seller_profiles")
    op.drop_index("ix_marketplace_seller_profiles_tenant_id", table_name="marketplace_seller_profiles")
    op.drop_table("marketplace_seller_profiles")
