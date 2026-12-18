from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.api.storefront import storefront_product_tenant_scope
from app.api.commerce import cart_variant_tenant_scope
from app.models.catalog import Product, ProductVariant


def test_storefront_scope_includes_legacy_products_owned_by_retailer():
    statement = select(Product.id).where(
        storefront_product_tenant_scope("tenant-1", "retailer-owner-1")
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "products.tenant_id =" in sql
    assert "products.retailer_id =" in sql
    assert "products.created_by =" in sql


def test_cart_variant_scope_accepts_legacy_variants_without_tenant_id():
    statement = select(ProductVariant.id).where(cart_variant_tenant_scope("tenant-1"))
    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "product_variants.tenant_id =" in sql
    assert "product_variants.tenant_id IS NULL" in sql
