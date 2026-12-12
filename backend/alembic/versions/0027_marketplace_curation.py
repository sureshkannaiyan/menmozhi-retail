"""Add marketplace curation and retailer soft deletion."""
from alembic import op
import sqlalchemy as sa

revision = "0027_marketplace_curation"
down_revision = "0026_services_marketplace"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("marketplace_visible", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tenants", sa.Column("marketplace_featured", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tenants", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("deleted_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.add_column("tenants", sa.Column("status_before_delete", sa.String(20), nullable=True))
    op.create_index("ix_tenants_marketplace_visible", "tenants", ["marketplace_visible"])
    op.create_index("ix_tenants_marketplace_featured", "tenants", ["marketplace_featured"])
    op.create_index("ix_tenants_deleted_at", "tenants", ["deleted_at"])


def downgrade():
    op.drop_index("ix_tenants_deleted_at", table_name="tenants")
    op.drop_index("ix_tenants_marketplace_featured", table_name="tenants")
    op.drop_index("ix_tenants_marketplace_visible", table_name="tenants")
    op.drop_column("tenants", "status_before_delete")
    op.drop_column("tenants", "deleted_by")
    op.drop_column("tenants", "deleted_at")
    op.drop_column("tenants", "marketplace_featured")
    op.drop_column("tenants", "marketplace_visible")
