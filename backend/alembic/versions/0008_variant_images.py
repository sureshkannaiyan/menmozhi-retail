"""Ensure product variants have an image URL column."""
from alembic import op
import sqlalchemy as sa

revision = "0008_variant_images"
down_revision = "0007_analytics_billing"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())

    columns = {
        column["name"]
        for column in inspector.get_columns("product_variants")
    }

    if "image_url" not in columns:
        op.add_column(
            "product_variants",
            sa.Column("image_url", sa.String(length=1000), nullable=True)
        )


def downgrade():
    # Preserve the column because migration 0003 may have created it
    # as part of the original ProductVariant model.
    pass
