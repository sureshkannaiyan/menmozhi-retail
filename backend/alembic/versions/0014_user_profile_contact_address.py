from alembic import op
import sqlalchemy as sa
revision = "0014_user_profile"
down_revision = "0013_instore_multiview_tryon"
branch_labels = None
depends_on = None
def upgrade():
    op.add_column("users", sa.Column("address_line1", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("address_line2", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("city", sa.String(length=100), nullable=True))
    op.add_column("users", sa.Column("state", sa.String(length=100), nullable=True))
    op.add_column("users", sa.Column("pincode", sa.String(length=12), nullable=True))
    op.add_column("users", sa.Column("country", sa.String(length=100), nullable=True, server_default="India"))
def downgrade():
    for col in ["country","pincode","state","city","address_line2","address_line1"]:
        op.drop_column("users", col)
