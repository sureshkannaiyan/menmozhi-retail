"""Allow Super Admin to exempt a retailer from marketplace listing subscription."""
from alembic import op
import sqlalchemy as sa

revision = "0030_marketplace_subscription_exemption"
down_revision = "0029_marketplace_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tenants",
        sa.Column(
            "marketplace_subscription_exempt",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_index(
        "ix_tenants_marketplace_subscription_exempt",
        "tenants",
        ["marketplace_subscription_exempt"],
    )


def downgrade():
    op.drop_index(
        "ix_tenants_marketplace_subscription_exempt",
        table_name="tenants",
    )
    op.drop_column("tenants", "marketplace_subscription_exempt")
