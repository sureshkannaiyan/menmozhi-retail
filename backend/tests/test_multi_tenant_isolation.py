import unittest
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.api.storefront import storefront_categories, storefront_product, storefront_products
from app.core.database import Base
from app.models import Role, User, Tenant, Branch
from app.models.catalog import Category, Product, ProductVariant


class MultiTenantStorefrontIsolationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

        role = Role(id="role-admin", code="admin", name="Retailer")
        self.db.add(role)
        self.db.flush()

        self.owner_a = User(
            id="owner-a", email="owner-a@example.test", full_name="Retailer A",
            password_hash="x", role_id=role.id, retailer_id="owner-a", tenant_id="tenant-a",
        )
        self.owner_b = User(
            id="owner-b", email="owner-b@example.test", full_name="Retailer B",
            password_hash="x", role_id=role.id, retailer_id="owner-b", tenant_id="tenant-b",
        )
        self.db.add_all([self.owner_a, self.owner_b])
        self.db.flush()

        self.tenant_a = Tenant(
            id="tenant-a", owner_user_id=self.owner_a.id, slug="retailer-a",
            display_name="Retailer A", status="active",
        )
        self.tenant_b = Tenant(
            id="tenant-b", owner_user_id=self.owner_b.id, slug="retailer-b",
            display_name="Retailer B", status="active",
        )
        self.db.add_all([self.tenant_a, self.tenant_b])
        self.db.flush()

        self.category_a = Category(
            id="category-a", tenant_id=self.tenant_a.id, name="Clothing", slug="clothing",
        )
        self.category_b = Category(
            id="category-b", tenant_id=self.tenant_b.id, name="Clothing", slug="clothing",
        )
        self.branch_a = Branch(
            id="branch-a", tenant_id=self.tenant_a.id, retailer_id=self.owner_a.id,
            code="MAIN", name="Main",
        )
        self.branch_b = Branch(
            id="branch-b", tenant_id=self.tenant_b.id, retailer_id=self.owner_b.id,
            code="MAIN", name="Main",
        )
        self.product_a = Product(
            id="product-a", sku="SHARED-SKU", name="Retailer A Shirt",
            retailer_id=self.owner_a.id, tenant_id=self.tenant_a.id,
            category_id=self.category_a.id, selling_price=Decimal("500.00"),
            tax_rate=Decimal("5"), status="approved", is_published=True,
            created_by=self.owner_a.id, updated_by=self.owner_a.id,
        )
        self.product_b = Product(
            id="product-b", sku="SHARED-SKU", name="Retailer B Shirt",
            retailer_id=self.owner_b.id, tenant_id=self.tenant_b.id,
            category_id=self.category_b.id, selling_price=Decimal("600.00"),
            tax_rate=Decimal("5"), status="approved", is_published=True,
            created_by=self.owner_b.id, updated_by=self.owner_b.id,
        )
        self.variant_a = ProductVariant(
            id="variant-a", product_id=self.product_a.id, tenant_id=self.tenant_a.id,
            sku="SHARED-VARIANT", barcode="SHARED-BARCODE", name="Medium",
        )
        self.variant_b = ProductVariant(
            id="variant-b", product_id=self.product_b.id, tenant_id=self.tenant_b.id,
            sku="SHARED-VARIANT", barcode="SHARED-BARCODE", name="Medium",
        )
        self.db.add_all([
            self.category_a, self.category_b, self.branch_a, self.branch_b,
            self.product_a, self.product_b, self.variant_a, self.variant_b,
        ])
        self.db.commit()

        self.request = Request({
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "path": "/storefront/products",
            "query_string": b"",
            "headers": [(b"host", b"marketplace.example.test")],
            "server": ("marketplace.example.test", 443),
            "client": ("127.0.0.1", 12345),
        })

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_storefront_catalogue_only_returns_selected_retailer_products(self):
        result_a = storefront_products(
            request=self.request, tenant_slug="retailer-a", db=self.db,
        )
        result_b = storefront_products(
            request=self.request, tenant_slug="retailer-b", db=self.db,
        )

        self.assertEqual([row["id"] for row in result_a["items"]], ["product-a"])
        self.assertEqual([row["id"] for row in result_b["items"]], ["product-b"])
        self.assertEqual(result_a["total"], 1)
        self.assertEqual(result_b["total"], 1)

    def test_product_id_from_another_store_is_not_resolvable(self):
        with self.assertRaises(HTTPException) as raised:
            storefront_product(
                product_id="product-b", request=self.request,
                tenant_slug="retailer-a", db=self.db,
            )
        self.assertEqual(raised.exception.status_code, 404)

    def test_storefront_categories_include_only_tenant_and_global_categories(self):
        rows_a = storefront_categories(
            request=self.request, tenant_slug="retailer-a", db=self.db,
        )
        rows_b = storefront_categories(
            request=self.request, tenant_slug="retailer-b", db=self.db,
        )
        self.assertEqual([row["id"] for row in rows_a], ["category-a"])
        self.assertEqual([row["id"] for row in rows_b], ["category-b"])

    def test_same_sku_variant_barcode_category_slug_and_branch_code_can_repeat_across_tenants(self):
        self.assertEqual(self.product_a.sku, self.product_b.sku)
        self.assertEqual(self.variant_a.sku, self.variant_b.sku)
        self.assertEqual(self.variant_a.barcode, self.variant_b.barcode)
        self.assertEqual(self.category_a.slug, self.category_b.slug)
        self.assertEqual(self.branch_a.code, self.branch_b.code)

    def test_duplicate_product_sku_within_one_tenant_is_rejected(self):
        duplicate = Product(
            id="product-a-duplicate", sku="SHARED-SKU", name="Duplicate A",
            retailer_id=self.owner_a.id, tenant_id=self.tenant_a.id,
            selling_price=Decimal("300.00"), tax_rate=Decimal("0"),
            status="approved", is_published=True,
            created_by=self.owner_a.id, updated_by=self.owner_a.id,
        )
        self.db.add(duplicate)
        with self.assertRaises(IntegrityError):
            self.db.flush()
        self.db.rollback()


if __name__ == "__main__":
    unittest.main()
