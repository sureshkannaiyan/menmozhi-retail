"""Add independent product listing fee exemption per tenant."""
from alembic import op
import sqlalchemy as sa

revision = "0038_product_listing_exemption"
down_revision = "0037_customer_body_measurements"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("tenants", sa.Column("products_subscription_exempt", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_tenants_products_subscription_exempt", "tenants", ["products_subscription_exempt"], unique=False)

def downgrade():
    op.drop_index("ix_tenants_products_subscription_exempt", table_name="tenants")
    op.drop_column("tenants", "products_subscription_exempt")
