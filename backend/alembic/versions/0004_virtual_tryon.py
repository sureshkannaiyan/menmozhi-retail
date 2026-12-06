from alembic import op
import sqlalchemy as sa
revision="0004_virtual_tryon"
down_revision="0003_catalog_inventory"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("client_service_wallets",
      sa.Column("id",sa.String(36),primary_key=True),sa.Column("currency",sa.String(3),nullable=False,server_default="INR"),
      sa.Column("balance",sa.Numeric(14,2),nullable=False,server_default="0"),sa.Column("monthly_allocation",sa.Numeric(14,2),nullable=False,server_default="0"),
      sa.Column("spending_limit",sa.Numeric(14,2)),sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False))
    op.create_table("client_credit_transactions",
      sa.Column("id",sa.String(36),primary_key=True),sa.Column("wallet_id",sa.String(36),sa.ForeignKey("client_service_wallets.id"),nullable=False),
      sa.Column("amount",sa.Numeric(14,2),nullable=False),sa.Column("balance_after",sa.Numeric(14,2),nullable=False),
      sa.Column("kind",sa.String(30),nullable=False),sa.Column("reference",sa.String(100)),sa.Column("description",sa.Text(),nullable=False),
      sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_client_credit_transactions_wallet_id","client_credit_transactions",["wallet_id"])
    op.create_index("ix_client_credit_transactions_reference","client_credit_transactions",["reference"])
    op.create_table("tryon_quota_settings",
      sa.Column("id",sa.String(36),primary_key=True),sa.Column("daily_limit",sa.Integer(),nullable=False,server_default="9"),
      sa.Column("client_ceiling",sa.Integer(),nullable=False,server_default="9"),sa.Column("service_charge",sa.Numeric(12,2),nullable=False,server_default="0"),
      sa.Column("enabled",sa.Boolean(),nullable=False,server_default=sa.true()),sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False))
    op.create_table("tryon_jobs",
      sa.Column("id",sa.String(36),primary_key=True),sa.Column("shopper_id",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
      sa.Column("product_id",sa.String(36),sa.ForeignKey("products.id"),nullable=False),sa.Column("status",sa.String(20),nullable=False),
      sa.Column("idempotency_key",sa.String(100),nullable=False,unique=True),sa.Column("customer_image_path",sa.Text(),nullable=False),
      sa.Column("result_image_path",sa.Text()),sa.Column("error_message",sa.Text()),sa.Column("charge_amount",sa.Numeric(12,2),nullable=False),
      sa.Column("quota_date",sa.Date(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
      sa.Column("started_at",sa.DateTime(timezone=True)),sa.Column("completed_at",sa.DateTime(timezone=True)),sa.Column("provider_usage",sa.JSON()))
    for col in ["shopper_id","product_id","status","quota_date"]:
      op.create_index("ix_tryon_jobs_"+col,"tryon_jobs",[col])
    op.create_table("tryon_daily_usage",
      sa.Column("id",sa.String(36),primary_key=True),sa.Column("shopper_id",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
      sa.Column("usage_date",sa.Date(),nullable=False),sa.Column("successful_count",sa.Integer(),nullable=False,server_default="0"),
      sa.UniqueConstraint("shopper_id","usage_date",name="uq_tryon_shopper_day"))
    op.create_index("ix_tryon_daily_usage_shopper_id","tryon_daily_usage",["shopper_id"])
    op.create_index("ix_tryon_daily_usage_usage_date","tryon_daily_usage",["usage_date"])

def downgrade():
    op.drop_table("tryon_daily_usage"); op.drop_table("tryon_jobs"); op.drop_table("tryon_quota_settings")
    op.drop_table("client_credit_transactions"); op.drop_table("client_service_wallets")
