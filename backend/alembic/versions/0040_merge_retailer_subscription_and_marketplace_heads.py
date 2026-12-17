"""Merge retailer subscription and marketplace migration branches."""

revision = "0040_merge_retailer_subscription_and_marketplace_heads"
down_revision = (
    "0035_retailer_subscriptions",
    "0039_tenant_account_enabled",
)
branch_labels = None
depends_on = None


def upgrade():
    # Both migration branches are already applied independently.
    pass


def downgrade():
    # This merge revision has no schema operations.
    pass
