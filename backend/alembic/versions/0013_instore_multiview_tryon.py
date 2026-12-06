from alembic import op
import sqlalchemy as sa

revision = "0013_instore_multiview_tryon"
down_revision = "0012_photo_processing_consent"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("tryon_jobs") as batch:
        batch.alter_column("product_id", existing_type=sa.String(length=36), nullable=True)
        batch.add_column(sa.Column("customer_images", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("garment_image_path", sa.Text(), nullable=True))
        batch.add_column(sa.Column("selected_views", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("result_images", sa.JSON(), nullable=True))

def downgrade():
    with op.batch_alter_table("tryon_jobs") as batch:
        batch.drop_column("result_images")
        batch.drop_column("selected_views")
        batch.drop_column("garment_image_path")
        batch.drop_column("customer_images")
        batch.alter_column("product_id", existing_type=sa.String(length=36), nullable=False)
