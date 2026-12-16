"""Add private customer body measurements."""
from alembic import op
import sqlalchemy as sa

revision = "0037_customer_body_measurements"
down_revision = "0036_listing_subscription_types"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "customer_body_measurements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("unit", sa.String(8), nullable=False, server_default="cm"),
        sa.Column("values", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_customer_body_measurements_user_id", "customer_body_measurements", ["user_id"], unique=True)

def downgrade():
    op.drop_index("ix_customer_body_measurements_user_id", table_name="customer_body_measurements")
    op.drop_table("customer_body_measurements")
