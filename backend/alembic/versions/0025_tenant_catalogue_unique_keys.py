"""Allow retailer-scoped category slugs, product SKUs and barcodes.

Revision ID: 0025_tenant_catalogue_unique_keys
Revises: 0024_multi_tenant_foundation
"""
from alembic import op
import sqlalchemy as sa

revision = "0025_tenant_catalogue_unique_keys"
down_revision = "0024_multi_tenant_foundation"
branch_labels = None
depends_on = None

CATALOGUE_INDEXES = {
    "categories": ("slug",),
    "branches": ("code",),
    "products": ("sku", "barcode"),
    "product_variants": ("sku",),
}


def upgrade():
    # Variant barcode was created as an unnamed single-column UNIQUE constraint
    # (PostgreSQL's default name is product_variants_barcode_key), not as an index.
    op.drop_constraint("product_variants_barcode_key", "product_variants", type_="unique")
    op.create_index("ix_product_variants_barcode", "product_variants", ["barcode"], unique=False)

    # Replace old global unique indexes with lookup indexes plus partial unique
    # indexes. Tenant-owned rows are unique within a tenant; unassigned legacy
    # platform rows remain globally unique.
    for table, columns in CATALOGUE_INDEXES.items():
        for column in columns:
            name = f"ix_{table}_{column}"
            op.drop_index(name, table_name=table)
            op.create_index(name, table, [column], unique=False)

            tenant_index = f"uq_{table}_tenant_{column}"
            global_index = f"uq_{table}_global_{column}"
            if column == "barcode":
                predicate_tenant = sa.text("tenant_id IS NOT NULL AND barcode IS NOT NULL")
                predicate_global = sa.text("tenant_id IS NULL AND barcode IS NOT NULL")
            else:
                predicate_tenant = sa.text("tenant_id IS NOT NULL")
                predicate_global = sa.text("tenant_id IS NULL")
            op.create_index(
                tenant_index, table, ["tenant_id", column], unique=True,
                postgresql_where=predicate_tenant, sqlite_where=predicate_tenant,
            )
            op.create_index(
                global_index, table, [column], unique=True,
                postgresql_where=predicate_global, sqlite_where=predicate_global,
            )


def downgrade():
    op.drop_index("uq_product_variants_tenant_barcode", table_name="product_variants")
    op.drop_index("uq_product_variants_global_barcode", table_name="product_variants")
    op.drop_index("ix_product_variants_barcode", table_name="product_variants")
    op.create_unique_constraint("product_variants_barcode_key", "product_variants", ["barcode"])
    for table, columns in CATALOGUE_INDEXES.items():
        for column in columns:
            op.drop_index(f"uq_{table}_tenant_{column}", table_name=table)
            op.drop_index(f"uq_{table}_global_{column}", table_name=table)
            op.drop_index(f"ix_{table}_{column}", table_name=table)
            op.create_index(f"ix_{table}_{column}", table, [column], unique=True)
