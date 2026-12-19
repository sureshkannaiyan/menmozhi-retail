"""Apply the requested standard retailer subscription fees."""
from decimal import Decimal

from alembic import op
import sqlalchemy as sa

revision = "0042_standard_sub_fees"
down_revision = "0041_sub_plan_terms"
branch_labels = None
depends_on = None


def upgrade():
    plans = sa.table(
        "retailer_subscription_plans",
        sa.column("code", sa.String()),
        sa.column("monthly_price", sa.Numeric(12, 2)),
        sa.column("quarterly_price", sa.Numeric(12, 2)),
        sa.column("half_yearly_price", sa.Numeric(12, 2)),
        sa.column("yearly_price", sa.Numeric(12, 2)),
        sa.column("gst_rate", sa.Numeric(5, 2)),
        sa.column("yearly_discount_percent", sa.Numeric(5, 2)),
        sa.column("is_active", sa.Boolean()),
    )

    common = {
        "gst_rate": Decimal("18.00"),
        "yearly_discount_percent": Decimal("0.00"),
        "is_active": True,
    }
    silver_prices = {
        "monthly_price": Decimal("99.00"),
        "quarterly_price": Decimal("269.00"),
        "half_yearly_price": Decimal("499.00"),
        "yearly_price": Decimal("899.00"),
    }
    gold_prices = {
        "monthly_price": Decimal("148.50"),
        "quarterly_price": Decimal("403.50"),
        "half_yearly_price": Decimal("748.50"),
        "yearly_price": Decimal("1348.50"),
    }

    op.execute(
        plans.update()
        .where(plans.c.code == "silver")
        .values(**silver_prices, **common)
    )
    op.execute(
        plans.update()
        .where(plans.c.code == "gold")
        .values(**gold_prices, **common)
    )


def downgrade():
    # Keep configured prices; reverting a migration must not silently
    # restore obsolete subscription fees.
    pass
