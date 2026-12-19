"""Apply the requested standard retailer subscription fees."""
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
    op.execute(
        plans.update().where(plans.c.code.in_([ "silver", "gold" ])).values(
            monthly_price=sa.literal(99),
            quarterly_price=sa.literal(269),
            half_yearly_price=sa.literal(499),
            yearly_price=sa.literal(899),
            gst_rate=sa.literal(18),
            yearly_discount_percent=sa.literal(0),
            is_active=sa.literal(True),
        )
    )

def downgrade():
    # Keep the configured prices; reverting a migration must not silently
    # restore obsolete subscription fees.
    pass
