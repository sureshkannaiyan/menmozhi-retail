"""Add annual marketplace subscriptions and seller settlement ledger."""
from alembic import op
import sqlalchemy as sa

revision = "0029_marketplace_billing"
down_revision = "0028_seller_payout_profile"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "marketplace_listing_subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("owner_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("razorpay_plan_id", sa.String(120), nullable=False),
        sa.Column("razorpay_subscription_id", sa.String(120), nullable=False, unique=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="created"),
        sa.Column("annual_fee", sa.Numeric(12, 2), nullable=False, server_default="99.00"),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="18.00"),
        sa.Column("gst_amount", sa.Numeric(12, 2), nullable=False, server_default="17.82"),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="116.82"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("current_start_at", sa.DateTime(timezone=True)),
        sa.Column("current_end_at", sa.DateTime(timezone=True)),
        sa.Column("next_charge_at", sa.DateTime(timezone=True)),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("last_payment_id", sa.String(120)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_marketplace_listing_subscriptions_tenant_id", "marketplace_listing_subscriptions", ["tenant_id"], unique=True)
    op.create_index("ix_marketplace_listing_subscriptions_owner_user_id", "marketplace_listing_subscriptions", ["owner_user_id"])
    op.create_index("ix_marketplace_listing_subscriptions_razorpay_subscription_id", "marketplace_listing_subscriptions", ["razorpay_subscription_id"], unique=True)
    op.create_index("ix_marketplace_listing_subscriptions_status", "marketplace_listing_subscriptions", ["status"])

    op.create_table(
        "marketplace_seller_ledger",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("retail_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("gross_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("platform_commission_rate", sa.Numeric(5, 2), nullable=False, server_default="15.00"),
        sa.Column("platform_commission", sa.Numeric(14, 2), nullable=False),
        sa.Column("seller_payable", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(24), nullable=False, server_default="payable"),
        sa.Column("settlement_reference", sa.String(120)),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_marketplace_seller_ledger_tenant_id", "marketplace_seller_ledger", ["tenant_id"])
    op.create_index("ix_marketplace_seller_ledger_order_id", "marketplace_seller_ledger", ["order_id"], unique=True)
    op.create_index("ix_marketplace_seller_ledger_status", "marketplace_seller_ledger", ["status"])

    op.create_table(
        "marketplace_settlements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("reference", sa.String(120), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="paid"),
        sa.Column("actor_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_marketplace_settlements_tenant_id", "marketplace_settlements", ["tenant_id"])


def downgrade():
    op.drop_index("ix_marketplace_settlements_tenant_id", table_name="marketplace_settlements")
    op.drop_table("marketplace_settlements")
    op.drop_index("ix_marketplace_seller_ledger_status", table_name="marketplace_seller_ledger")
    op.drop_index("ix_marketplace_seller_ledger_order_id", table_name="marketplace_seller_ledger")
    op.drop_index("ix_marketplace_seller_ledger_tenant_id", table_name="marketplace_seller_ledger")
    op.drop_table("marketplace_seller_ledger")
    op.drop_index("ix_marketplace_listing_subscriptions_status", table_name="marketplace_listing_subscriptions")
    op.drop_index("ix_marketplace_listing_subscriptions_razorpay_subscription_id", table_name="marketplace_listing_subscriptions")
    op.drop_index("ix_marketplace_listing_subscriptions_owner_user_id", table_name="marketplace_listing_subscriptions")
    op.drop_index("ix_marketplace_listing_subscriptions_tenant_id", table_name="marketplace_listing_subscriptions")
    op.drop_table("marketplace_listing_subscriptions")
