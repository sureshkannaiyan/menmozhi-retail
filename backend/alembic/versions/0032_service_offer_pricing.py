"""Add seller-controlled service offer pricing."""
from alembic import op
import sqlalchemy as sa

revision = "0032_service_offer_pricing"
down_revision = "0031_service_reviews"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("service_listings", sa.Column("offer_price", sa.Numeric(14, 2), nullable=True))
    op.add_column("service_listings", sa.Column("offer_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("service_listings", sa.Column("offer_starts_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("service_listings", sa.Column("offer_ends_at", sa.DateTime(timezone=True), nullable=True))

def downgrade():
    op.drop_column("service_listings", "offer_ends_at")
    op.drop_column("service_listings", "offer_starts_at")
    op.drop_column("service_listings", "offer_enabled")
    op.drop_column("service_listings", "offer_price")
