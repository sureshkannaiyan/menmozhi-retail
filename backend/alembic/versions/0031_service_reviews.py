"""Add booking-verified service reviews and moderation."""
from alembic import op
import sqlalchemy as sa

revision = "0031_service_reviews"
down_revision = "0030_marketplace_subscription_exemption"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "service_reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("service_id", sa.String(36), sa.ForeignKey("service_listings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("booking_id", sa.String(36), sa.ForeignKey("service_bookings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("is_visible", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("moderated_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("moderation_note", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("booking_id", name="uq_service_review_booking"),
    )
    op.create_index("ix_service_reviews_service_id", "service_reviews", ["service_id"])
    op.create_index("ix_service_reviews_booking_id", "service_reviews", ["booking_id"], unique=True)
    op.create_index("ix_service_reviews_customer_id", "service_reviews", ["customer_id"])
    op.create_index("ix_service_reviews_tenant_id", "service_reviews", ["tenant_id"])
    op.create_index("ix_service_reviews_is_visible", "service_reviews", ["is_visible"])
    op.create_index("ix_service_reviews_is_deleted", "service_reviews", ["is_deleted"])
    op.create_index("ix_service_reviews_public", "service_reviews", ["service_id", "is_visible", "is_deleted"])
    op.create_index("ix_service_reviews_tenant_created", "service_reviews", ["tenant_id", "created_at"])

def downgrade():
    op.drop_table("service_reviews")
