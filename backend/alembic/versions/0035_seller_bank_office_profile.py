"""Add seller bank account type and office address."""
from alembic import op
import sqlalchemy as sa

revision = "0035_seller_bank_office_profile"
down_revision = "0034_guest_checkout"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("marketplace_seller_profiles", sa.Column("bank_account_type", sa.String(16), nullable=True))
    op.add_column("marketplace_seller_profiles", sa.Column("office_address", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("marketplace_seller_profiles", "office_address")
    op.drop_column("marketplace_seller_profiles", "bank_account_type")
