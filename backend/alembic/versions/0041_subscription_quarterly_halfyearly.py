"""Add quarterly and half-yearly retailer subscription prices."""
from alembic import op
import sqlalchemy as sa

revision = "0041_subscription_quarterly_halfyearly"
down_revision = "0040_merge_sub_heads"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("retailer_subscription_plans", sa.Column("quarterly_price", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("retailer_subscription_plans", sa.Column("half_yearly_price", sa.Numeric(12, 2), nullable=False, server_default="0"))

def downgrade():
    op.drop_column("retailer_subscription_plans", "half_yearly_price")
    op.drop_column("retailer_subscription_plans", "quarterly_price")
