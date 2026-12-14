"""Support anonymous retail orders and service bookings."""

from alembic import op
import sqlalchemy as sa

revision = "0034_guest_checkout"
down_revision = "0033_service_review_reports"
branch_labels = None
depends_on = None


def upgrade():
    # Existing registered-customer rows remain unchanged.
    op.alter_column("commerce_activity_events", "user_id", existing_type=sa.String(length=36), nullable=True)
    op.alter_column("retail_orders", "user_id", existing_type=sa.String(length=36), nullable=True)
    op.add_column("retail_orders", sa.Column("guest_name", sa.String(length=160), nullable=True))
    op.add_column("retail_orders", sa.Column("guest_email", sa.String(length=254), nullable=True))
    op.add_column("retail_orders", sa.Column("guest_phone", sa.String(length=30), nullable=True))
    op.add_column("retail_orders", sa.Column("guest_access_token_hash", sa.String(length=64), nullable=True))
    op.add_column("retail_orders", sa.Column("guest_access_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_retail_orders_guest_email", "retail_orders", ["guest_email"])
    op.create_index("ix_retail_orders_guest_access_token_hash", "retail_orders", ["guest_access_token_hash"])

    op.alter_column("service_bookings", "customer_id", existing_type=sa.String(length=36), nullable=True)
    op.add_column("service_bookings", sa.Column("guest_name", sa.String(length=160), nullable=True))
    op.add_column("service_bookings", sa.Column("guest_email", sa.String(length=254), nullable=True))
    op.add_column("service_bookings", sa.Column("guest_phone", sa.String(length=30), nullable=True))
    op.add_column("service_bookings", sa.Column("guest_access_token_hash", sa.String(length=64), nullable=True))
    op.add_column("service_bookings", sa.Column("guest_access_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_service_bookings_guest_email", "service_bookings", ["guest_email"])
    op.create_index("ix_service_bookings_guest_access_token_hash", "service_bookings", ["guest_access_token_hash"])


def downgrade():
    op.drop_index("ix_service_bookings_guest_access_token_hash", table_name="service_bookings")
    op.drop_index("ix_service_bookings_guest_email", table_name="service_bookings")
    op.drop_column("service_bookings", "guest_access_expires_at")
    op.drop_column("service_bookings", "guest_access_token_hash")
    op.drop_column("service_bookings", "guest_phone")
    op.drop_column("service_bookings", "guest_email")
    op.drop_column("service_bookings", "guest_name")
    op.alter_column("service_bookings", "customer_id", existing_type=sa.String(length=36), nullable=False)

    op.drop_index("ix_retail_orders_guest_access_token_hash", table_name="retail_orders")
    op.drop_index("ix_retail_orders_guest_email", table_name="retail_orders")
    op.drop_column("retail_orders", "guest_access_expires_at")
    op.drop_column("retail_orders", "guest_access_token_hash")
    op.drop_column("retail_orders", "guest_phone")
    op.drop_column("retail_orders", "guest_email")
    op.drop_column("retail_orders", "guest_name")
    op.alter_column("retail_orders", "user_id", existing_type=sa.String(length=36), nullable=False)
    op.alter_column("commerce_activity_events", "user_id", existing_type=sa.String(length=36), nullable=False)
