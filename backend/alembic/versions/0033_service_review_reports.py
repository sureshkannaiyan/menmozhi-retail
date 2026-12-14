"""Add report queue fields to service reviews."""
from alembic import op
import sqlalchemy as sa

revision = "0033_service_review_reports"
down_revision = "0032_service_offer_pricing"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("service_reviews", sa.Column("is_reported", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("service_reviews", sa.Column("report_reason", sa.String(500), nullable=True))
    op.add_column("service_reviews", sa.Column("report_count", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_service_reviews_is_reported", "service_reviews", ["is_reported"])

def downgrade():
    op.drop_index("ix_service_reviews_is_reported", table_name="service_reviews")
    op.drop_column("service_reviews", "report_count")
    op.drop_column("service_reviews", "report_reason")
    op.drop_column("service_reviews", "is_reported")
