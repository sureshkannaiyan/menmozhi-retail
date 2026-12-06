"""Product catalogue, approval and inventory tables."""
from alembic import op
from app.models import Category, Product, ProductVariant, ProductImage, ProductApproval, Inventory, StockMovement

revision = '0003_catalog_inventory'
down_revision = '0002_access_auth'
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    for model in (Category, Product, ProductVariant, ProductImage, ProductApproval, Inventory, StockMovement):
        model.__table__.create(bind=bind, checkfirst=True)

def downgrade():
    bind = op.get_bind()
    for model in (StockMovement, Inventory, ProductApproval, ProductImage, ProductVariant, Product, Category):
        model.__table__.drop(bind=bind, checkfirst=True)
