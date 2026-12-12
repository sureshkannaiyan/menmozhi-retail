import unittest
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.api.storefront import storefront_categories, storefront_product, storefront_products
from app.api.commerce import cart_items_for_tenant
from app.api.routes import account_in_retailer_scope, build_account_list_query
from app.api.analytics import tenant_order_filters, tenant_tryon_filters
from app.services.order_notifications import order_business_profile
from app.core.database import Base
from app.models import Role, User, Tenant, TenantSetting, BusinessSetting, Branch, RetailOrder, TryOnJob
from app.models.catalog import Category, Product, ProductVariant
from app.services.tenancy import resolve_public_tenant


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

    def test_unmapped_marketplace_host_never_falls_back_to_the_only_active_tenant(self):
        self.tenant_b.status = "suspended"
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            resolve_public_tenant(
                self.db, tenant_slug=None, host="marketplace.example.test",
            )

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("Store identifier is required", raised.exception.detail)

    def test_assigned_custom_domain_resolves_its_tenant(self):
        self.tenant_b.custom_domain = "retailer-b.example.test"
        self.db.commit()

        tenant = resolve_public_tenant(
            self.db, tenant_slug=None, host="retailer-b.example.test:443",
        )

        self.assertEqual(tenant.id, self.tenant_b.id)

    def test_explicit_tenant_slug_resolves_on_shared_marketplace_host(self):
        tenant = resolve_public_tenant(
            self.db, tenant_slug="retailer-a", host="marketplace.example.test",
        )

        self.assertEqual(tenant.id, self.tenant_a.id)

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


    def _add_customer(self):
        role = self.db.get(Role, "role-customer")
        if not role:
            role = Role(id="role-customer", code="customer", name="Customer")
            self.db.add(role)
            self.db.flush()
        customer = self.db.get(User, "customer-shared")
        if not customer:
            customer = User(
                id="customer-shared", email="customer@example.test", full_name="Shared Customer",
                password_hash="x", role_id=role.id, tenant_id=self.tenant_a.id,
                retailer_id=self.owner_a.id, parent_user_id=self.owner_a.id,
            )
            self.db.add(customer)
            self.db.flush()
        return customer

    def _add_order(self, order_id, customer, tenant, retailer):
        order = RetailOrder(
            id=order_id, order_number=f"MMZ-{order_id.upper()}",
            user_id=customer.id, retailer_id=retailer.id, tenant_id=tenant.id,
            status="confirmed", payment_status="paid", payment_method="cod",
            address_snapshot={"recipient_name": customer.full_name},
            subtotal=Decimal("500.00"), discount=Decimal("0.00"),
            tax_amount=Decimal("25.00"), shipping_amount=Decimal("0.00"),
            total=Decimal("525.00"), currency="INR", idempotency_key=f"idem-{order_id}",
        )
        self.db.add(order)
        return order

    def test_shared_customer_appears_in_each_retailer_directory_only_after_a_purchase(self):
        customer = self._add_customer()
        self.db.flush()
        rows_before = self.db.scalars(build_account_list_query(self.db, self.owner_b)).all()
        self.assertNotIn("customer-shared", {row.id for row in rows_before})

        self._add_order("order-b-customer", customer, self.tenant_b, self.owner_b)
        self.db.commit()
        rows_b = self.db.scalars(build_account_list_query(self.db, self.owner_b)).all()
        rows_a = self.db.scalars(build_account_list_query(self.db, self.owner_a)).all()

        self.assertIn("customer-shared", {row.id for row in rows_b})
        self.assertIn("customer-shared", {row.id for row in rows_a})
        self.assertTrue(account_in_retailer_scope(self.db, self.owner_b, customer))
        self.assertTrue(account_in_retailer_scope(self.db, self.owner_a, customer))

    def test_tenant_order_report_filters_keep_each_store_separate(self):
        customer = self._add_customer()
        self._add_order("order-a-report", customer, self.tenant_a, self.owner_a)
        self._add_order("order-b-report", customer, self.tenant_b, self.owner_b)
        self.db.commit()

        ids_a = set(self.db.scalars(select(RetailOrder.id).where(*tenant_order_filters(self.db, self.owner_a))).all())
        ids_b = set(self.db.scalars(select(RetailOrder.id).where(*tenant_order_filters(self.db, self.owner_b))).all())

        self.assertEqual(ids_a, {"order-a-report"})
        self.assertEqual(ids_b, {"order-b-report"})

    def test_tryon_report_follows_product_tenant_for_cross_store_customers(self):
        customer = self._add_customer()
        self.db.add_all([
            TryOnJob(
                id="tryon-product-b", shopper_id=customer.id, product_id=self.product_b.id,
                status="succeeded", idempotency_key="tryon-b", customer_image_path="customer.jpg",
                quota_date=date.today(),
            ),
            TryOnJob(
                id="tryon-no-product-a", shopper_id=customer.id, product_id=None,
                status="succeeded", idempotency_key="tryon-a", customer_image_path="customer.jpg",
                quota_date=date.today(),
            ),
        ])
        self.db.commit()

        count_a = self.db.scalar(select(func.count()).select_from(TryOnJob).where(
            TryOnJob.status=="succeeded", *tenant_tryon_filters(self.db, self.owner_a, datetime.now(timezone.utc)-timedelta(days=1), datetime.now(timezone.utc)+timedelta(days=1))
        ))
        count_b = self.db.scalar(select(func.count()).select_from(TryOnJob).where(
            TryOnJob.status=="succeeded", *tenant_tryon_filters(self.db, self.owner_b, date.min, date.max)
        ))

        self.assertEqual(count_a, 1)
        self.assertEqual(count_b, 1)

    def test_multi_store_cart_checkout_selects_only_requested_tenant_rows(self):
        rows = [
            SimpleNamespace(product_id="product-a", tenant_id=None),
            SimpleNamespace(product_id="product-b", tenant_id="tenant-b"),
        ]
        selected = cart_items_for_tenant(
            rows, {"product-a": self.product_a, "product-b": self.product_b}, self.tenant_a.id,
        )
        self.assertEqual(selected, [rows[0]])
        self.assertEqual(rows[0].tenant_id, self.tenant_a.id)
        self.assertEqual(rows[1].tenant_id, self.tenant_b.id)

    def test_cart_rows_with_conflicting_tenant_ownership_are_rejected(self):
        rows = [SimpleNamespace(product_id="product-a", tenant_id=self.tenant_b.id)]
        with self.assertRaises(HTTPException) as raised:
            cart_items_for_tenant(rows, {"product-a": self.product_a}, self.tenant_a.id)
        self.assertEqual(raised.exception.status_code, 409)

    def test_order_notifications_use_only_the_ordering_tenant_business_profile(self):
        self.db.add_all([
            TenantSetting(
                id="tenant-setting-a", tenant_id=self.tenant_a.id,
                key="business_profile", value={"display_name": "Store A", "email": "a@example.test"},
            ),
            BusinessSetting(
                id="global-profile", key="business_profile",
                value={"display_name": "Global Store", "email": "global@example.test"},
            ),
        ])
        self.db.commit()
        order_a = SimpleNamespace(tenant_id=self.tenant_a.id, retailer_id=self.owner_a.id)
        order_b = SimpleNamespace(tenant_id=self.tenant_b.id, retailer_id=self.owner_b.id)

        self.assertEqual(order_business_profile(self.db, order_a)["email"], "a@example.test")
        self.assertEqual(order_business_profile(self.db, order_b), {})


if __name__ == "__main__":
    unittest.main()
