"""Split marketplace listing subscriptions by products and services; configure fees."""
from alembic import op
from datetime import datetime, timezone
import sqlalchemy as sa

revision = "0036_listing_subscription_types"
down_revision = "0035_seller_bank_office_profile"
branch_labels = None
depends_on = None


def upgrade():
    # The original schema has BOTH a tenant-only unique constraint and an
    # explicitly-created unique index. Remove both so a tenant can hold one
    # subscription per listing type.
    op.drop_constraint(
        "marketplace_listing_subscriptions_tenant_id_key",
        "marketplace_listing_subscriptions",
        type_="unique",
    )
    op.drop_index(
        "ix_marketplace_listing_subscriptions_tenant_id",
        table_name="marketplace_listing_subscriptions",
    )

    op.add_column(
        "marketplace_listing_subscriptions",
        sa.Column("listing_type", sa.String(20), nullable=False, server_default="services"),
    )
    op.create_index(
        "ix_marketplace_listing_subscriptions_tenant_id",
        "marketplace_listing_subscriptions",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_marketplace_listing_subscriptions_listing_type",
        "marketplace_listing_subscriptions",
        ["listing_type"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_marketplace_listing_tenant_type",
        "marketplace_listing_subscriptions",
        ["tenant_id", "listing_type"],
    )

    op.create_table(
        "marketplace_listing_pricing",
        sa.Column("listing_type", sa.String(20), primary_key=True),
        sa.Column("fee", sa.Numeric(12, 2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False, server_default="18.00"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    seeded_at = datetime.now(timezone.utc)
    op.bulk_insert(
        sa.table(
            "marketplace_listing_pricing",
            sa.column("listing_type", sa.String),
            sa.column("fee", sa.Numeric),
            sa.column("gst_rate", sa.Numeric),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        ),
        [
            {"listing_type": "products", "fee": 49, "gst_rate": 18, "updated_at": seeded_at},
            {"listing_type": "services", "fee": 99, "gst_rate": 18, "updated_at": seeded_at},
        ],
    )


def downgrade():
    op.drop_table("marketplace_listing_pricing")
    op.drop_constraint(
        "uq_marketplace_listing_tenant_type",
        "marketplace_listing_subscriptions",
        type_="unique",
    )
    op.drop_index(
        "ix_marketplace_listing_subscriptions_listing_type",
        table_name="marketplace_listing_subscriptions",
    )
    op.drop_index(
        "ix_marketplace_listing_subscriptions_tenant_id",
        table_name="marketplace_listing_subscriptions",
    )
    op.drop_column("marketplace_listing_subscriptions", "listing_type")

    # Restore the two tenant-only uniqueness objects present in the original
    # schema, preserving compatibility with the pre-migration structure.
    op.create_unique_constraint(
        "marketplace_listing_subscriptions_tenant_id_key",
        "marketplace_listing_subscriptions",
        ["tenant_id"],
    )
    op.create_index(
        "ix_marketplace_listing_subscriptions_tenant_id",
        "marketplace_listing_subscriptions",
        ["tenant_id"],
        unique=True,
    )
