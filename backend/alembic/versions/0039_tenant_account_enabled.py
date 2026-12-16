"""Add tenant-wide retailer account enable flag."""
from alembic import op
import sqlalchemy as sa

revision = "0039_tenant_account_enabled"
down_revision = "0038_product_listing_exemption"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("tenants", sa.Column("account_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_index("ix_tenants_account_enabled", "tenants", ["account_enabled"], unique=False)

def downgrade():
    op.drop_index("ix_tenants_account_enabled", table_name="tenants")
    op.drop_column("tenants", "account_enabled")
