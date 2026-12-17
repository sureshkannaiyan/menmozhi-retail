"""Add Silver/Gold retailer subscription billing tables."""
from alembic import op
import sqlalchemy as sa

revision = "0035_retailer_subscriptions"
down_revision = "0034_guest_checkout"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retailer_subscription_plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("monthly_price", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("yearly_price", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="18"),
        sa.Column("yearly_discount_percent", sa.Numeric(5, 2), nullable=False, server_default="5"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code", name="uq_retailer_subscription_plan_code"),
    )
    op.create_table(
        "retailer_subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("retailer_subscription_plans.id"), nullable=False),
        sa.Column("plan_code", sa.String(20), nullable=False),
        sa.Column("billing_period", sa.String(12), nullable=False),
        sa.Column("base_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="18"),
        sa.Column("gst_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("razorpay_plan_id", sa.String(120)),
        sa.Column("razorpay_subscription_id", sa.String(120), unique=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="created"),
        sa.Column("current_start_at", sa.DateTime(timezone=True)),
        sa.Column("current_end_at", sa.DateTime(timezone=True)),
        sa.Column("next_charge_at", sa.DateTime(timezone=True)),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("last_payment_id", sa.String(120)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ("tenant_id", "plan_id", "razorpay_subscription_id", "status"):
        op.create_index(f"ix_retailer_subscriptions_{column}", "retailer_subscriptions", [column])
    op.create_table(
        "retailer_subscription_invoices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("subscription_id", sa.String(36), sa.ForeignKey("retailer_subscriptions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_number", sa.String(40), nullable=False, unique=True),
        sa.Column("billing_period", sa.String(12), nullable=False),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("gst_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(20), nullable=False, server_default="unpaid"),
        sa.Column("razorpay_payment_id", sa.String(120), unique=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("receipt_reference", sa.String(120)),
        sa.Column("notes", sa.Text()),
    )
    for column in ("subscription_id", "tenant_id", "invoice_number", "status"):
        op.create_index(f"ix_retailer_subscription_invoices_{column}", "retailer_subscription_invoices", [column])


def downgrade():
    op.drop_table("retailer_subscription_invoices")
    op.drop_table("retailer_subscriptions")
    op.drop_table("retailer_subscription_plans")
