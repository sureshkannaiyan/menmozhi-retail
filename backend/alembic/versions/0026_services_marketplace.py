"""Add service marketplace listings/bookings and typed catalogue categories."""
from alembic import op
import sqlalchemy as sa

revision = "0026_services_marketplace"
down_revision = "0025_tenant_catalogue_unique_keys"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("categories", sa.Column("listing_type", sa.String(length=20), nullable=False, server_default="products"))
    op.create_table(
        "service_listings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category_id", sa.String(36), sa.ForeignKey("categories.id", ondelete="SET NULL")),
        sa.Column("provider_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(220), nullable=False), sa.Column("slug", sa.String(240), nullable=False),
        sa.Column("description", sa.Text()), sa.Column("service_type", sa.String(30), nullable=False, server_default="appointment"),
        sa.Column("pricing_mode", sa.String(30), nullable=False, server_default="fixed"),
        sa.Column("price", sa.Numeric(14,2)), sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("duration_minutes", sa.Integer()), sa.Column("location_mode", sa.String(30), nullable=False, server_default="at_provider"),
        sa.Column("location_text", sa.String(500)), sa.Column("contact_phone", sa.String(30)),
        sa.Column("images", sa.JSON(), nullable=False, server_default="[]"), sa.Column("availability", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("booking_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("vto_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_service_listings_tenant_id","service_listings",["tenant_id"])
    op.create_index("ix_service_listings_category_id","service_listings",["category_id"])
    op.create_index("ix_service_listings_provider_user_id","service_listings",["provider_user_id"])
    op.create_index("ix_service_listings_name","service_listings",["name"])
    op.create_index("ix_service_listings_slug","service_listings",["slug"])
    op.create_index("ix_service_listings_status","service_listings",["status"])
    op.create_index("uq_service_listings_tenant_slug","service_listings",["tenant_id","slug"],unique=True)
    op.create_index("ix_service_listings_tenant_status","service_listings",["tenant_id","status"])
    op.create_table(
        "service_bookings",
        sa.Column("id",sa.String(36),primary_key=True), sa.Column("booking_number",sa.String(40),nullable=False,unique=True),
        sa.Column("tenant_id",sa.String(36),sa.ForeignKey("tenants.id",ondelete="CASCADE"),nullable=False),
        sa.Column("service_id",sa.String(36),sa.ForeignKey("service_listings.id",ondelete="CASCADE"),nullable=False),
        sa.Column("customer_id",sa.String(36),sa.ForeignKey("users.id",ondelete="CASCADE"),nullable=False),
        sa.Column("assigned_user_id",sa.String(36),sa.ForeignKey("users.id",ondelete="SET NULL")),
        sa.Column("starts_at",sa.DateTime(timezone=True),nullable=False),sa.Column("ends_at",sa.DateTime(timezone=True)),
        sa.Column("status",sa.String(30),nullable=False,server_default="requested"),sa.Column("payment_status",sa.String(30),nullable=False,server_default="pending"),
        sa.Column("quoted_price",sa.Numeric(14,2)),sa.Column("currency",sa.String(3),nullable=False,server_default="INR"),
        sa.Column("customer_note",sa.Text()),sa.Column("service_address",sa.Text()),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False),
    )
    for name,table,col in [
        ("ix_service_bookings_booking_number","service_bookings","booking_number"),
        ("ix_service_bookings_tenant_id","service_bookings","tenant_id"),
        ("ix_service_bookings_service_id","service_bookings","service_id"),
        ("ix_service_bookings_customer_id","service_bookings","customer_id"),
        ("ix_service_bookings_starts_at","service_bookings","starts_at"),
    ]: op.create_index(name,table,[col],unique=(col=="booking_number"))
    op.create_index("ix_service_bookings_tenant_start","service_bookings",["tenant_id","starts_at"])

def downgrade():
    op.drop_table("service_bookings")
    op.drop_table("service_listings")
    op.drop_column("categories","listing_type")
