"""Allow retailer-scoped category slugs, branch codes, product SKUs and barcodes.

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
    "product_variants": ("sku", "barcode"),
}


def _indexes(bind, table):
    return {row["name"] for row in sa.inspect(bind).get_indexes(table)}


def _ensure_index(bind, name, table, columns, *, unique=False, **kwargs):
    if name not in _indexes(bind, table):
        op.create_index(name, table, columns, unique=unique, **kwargs)


def upgrade():
    bind = op.get_bind()

    # Variant barcode was historically declared as a unique column constraint,
    # not an index. Drop it when upgrading an existing database; fresh installs
    # created from current model metadata already have the non-unique lookup index.
    variant_barcode_uniques = [
        row for row in sa.inspect(bind).get_unique_constraints("product_variants")
        if row.get("column_names") == ["barcode"]
    ]
    for constraint in variant_barcode_uniques:
        if constraint.get("name"):
            op.drop_constraint(constraint["name"], "product_variants", type_="unique")
    _ensure_index(bind, "ix_product_variants_barcode", "product_variants", ["barcode"], unique=False)

    # Replace global unique indexes with lookup indexes plus partial unique
    # indexes. Tenant-owned rows are unique inside one tenant; unassigned legacy
    # platform rows retain their own global uniqueness scope.
    for table, columns in CATALOGUE_INDEXES.items():
        for column in columns:
            name = f"ix_{table}_{column}"
            if name in _indexes(bind, table):
                op.drop_index(name, table_name=table)
            _ensure_index(bind, name, table, [column], unique=False)

            if column == "barcode":
                predicate_tenant = sa.text("tenant_id IS NOT NULL AND barcode IS NOT NULL")
                predicate_global = sa.text("tenant_id IS NULL AND barcode IS NOT NULL")
            else:
                predicate_tenant = sa.text("tenant_id IS NOT NULL")
                predicate_global = sa.text("tenant_id IS NULL")
            tenant_index = f"uq_{table}_tenant_{column}"
            global_index = f"uq_{table}_global_{column}"
            _ensure_index(
                bind, tenant_index, table, ["tenant_id", column], unique=True,
                postgresql_where=predicate_tenant, sqlite_where=predicate_tenant,
            )
            _ensure_index(
                bind, global_index, table, [column], unique=True,
                postgresql_where=predicate_global, sqlite_where=predicate_global,
            )


def downgrade():
    bind = op.get_bind()
    for table, columns in CATALOGUE_INDEXES.items():
        for column in columns:
            for name in (f"uq_{table}_tenant_{column}", f"uq_{table}_global_{column}"):
                if name in _indexes(bind, table):
                    op.drop_index(name, table_name=table)
            lookup_index = f"ix_{table}_{column}"
            if lookup_index in _indexes(bind, table):
                op.drop_index(lookup_index, table_name=table)
            op.create_index(lookup_index, table, [column], unique=True)

    for name in ("uq_product_variants_tenant_barcode", "uq_product_variants_global_barcode"):
        if name in _indexes(bind, "product_variants"):
            op.drop_index(name, table_name="product_variants")
    if "ix_product_variants_barcode" in _indexes(bind, "product_variants"):
        op.drop_index("ix_product_variants_barcode", table_name="product_variants")
    op.create_unique_constraint("product_variants_barcode_key", "product_variants", ["barcode"])
