import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import HTTPException

from app.api.commerce import record_order_activity, allocate_inventory_across_branches, make_orders_xlsx, order_scope_filters, resolve_checkout_retailer_id, orders_view_access
from sqlalchemy import select
from app.models import RetailOrder

from app.models import (
    CommerceActivityEvent,
    RetailOrderStatusEvent,
    CustomerIssue,
    CustomerIssueMessage,
)


class CommerceHistoryModelTests(unittest.TestCase):
    def test_activity_events_retain_product_snapshot(self):
        self.assertEqual(CommerceActivityEvent.__tablename__, "commerce_activity_events")
        for column in ("user_id", "event_type", "product_name", "sku", "quantity", "created_at"):
            self.assertIn(column, CommerceActivityEvent.__table__.columns)

    def test_order_activity_retains_checkout_contact_and_order_details(self):
        db = Mock()
        db.scalars.return_value.all.return_value = [
            SimpleNamespace(product_name="Blue T-shirt", sku="TS-001", variant_id="variant-1", quantity=2),
            SimpleNamespace(product_name="Cotton Saree", sku="SR-002", variant_id=None, quantity=1),
        ]
        order = SimpleNamespace(
            id="order-123",
            order_number="MMZ-261208-ABC123",
            user_id="customer-123",
            payment_method="cod",
            payment_status="pending",
            status="confirmed",
            total=Decimal("1850.00"),
            currency="INR",
            address_snapshot={"recipient_name": "A Customer", "phone": "9876543210"},
        )

        record_order_activity(db, order, "cod_opted")

        event = db.add.call_args.args[0]
        self.assertEqual(event.user_id, "customer-123")
        self.assertEqual(event.event_type, "cod_opted")
        self.assertEqual(event.product_name, "Order MMZ-261208-ABC123")
        self.assertEqual(event.quantity, 3)
        self.assertEqual(event.unit_price, Decimal("1850.00"))
        self.assertEqual(event.extra_data["order_id"], "order-123")
        self.assertEqual(event.extra_data["order_number"], "MMZ-261208-ABC123")
        self.assertEqual(event.extra_data["payment_method"], "cod")
        self.assertEqual(event.extra_data["contact_phone"], "9876543210")
        self.assertEqual(len(event.extra_data["products"]), 2)

    def test_checkout_allocates_quantity_across_multiple_active_branches(self):
        first = SimpleNamespace(id="inventory-a", branch_id="branch-a", quantity=2, reserved_quantity=1, updated_at=None)
        second = SimpleNamespace(id="inventory-b", branch_id="branch-b", quantity=5, reserved_quantity=3, updated_at=None)
        db = Mock()
        db.scalars.return_value.all.return_value = [first, second]

        allocations = allocate_inventory_across_branches(db, "product-1", None, 3)

        self.assertEqual([(row.id, quantity) for row, quantity in allocations],
                         [("inventory-a", 1), ("inventory-b", 2)])

    def test_checkout_rejects_only_when_total_available_stock_is_insufficient(self):
        first = SimpleNamespace(id="inventory-a", branch_id="branch-a", quantity=2, reserved_quantity=1, updated_at=None)
        second = SimpleNamespace(id="inventory-b", branch_id="branch-b", quantity=1, reserved_quantity=1, updated_at=None)
        db = Mock()
        db.scalars.return_value.all.return_value = [first, second]

        with self.assertRaises(HTTPException) as caught:
            allocate_inventory_across_branches(db, "product-1", None, 2)

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("across available branches", caught.exception.detail)

    def test_conversion_event_names_fit_activity_column(self):
        for event_name in ("tryon_clicked", "checkout_started", "cod_opted",
                           "payment_failed", "payment_abandoned", "purchase_succeeded"):
            self.assertLessEqual(len(event_name), CommerceActivityEvent.__table__.c.event_type.type.length)


    def test_retailer_can_view_own_and_shared_catalog_orders_without_other_tenants(self):
        db = Mock()
        retailer = SimpleNamespace(
            id="retailer-a",
            retailer_id="retailer-a",
            parent_user_id=None,
            role=SimpleNamespace(code="admin"),
        )

        query = select(RetailOrder.id).where(*order_scope_filters(db, retailer))
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("retail_orders.retailer_id IN ('retailer-a')", sql)
        self.assertIn("retail_orders.retailer_id IS NULL", sql)
        self.assertNotIn("retailer-b", sql)

    def test_staff_can_view_tenant_orders_within_assigned_branches(self):
        db = Mock()
        db.scalars.return_value.all.return_value = ["branch-a"]
        staff = SimpleNamespace(
            id="staff-a",
            retailer_id=None,
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="end_user"),
        )

        query = select(RetailOrder.id).where(*order_scope_filters(db, staff))
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("retail_orders.retailer_id IN ('retailer-a')", sql)
        self.assertIn("retail_orders.retailer_id IS NULL", sql)
        self.assertIn("retail_orders.branch_id IS NULL", sql)
        self.assertIn("retail_orders.branch_id IN ('branch-a')", sql)
        self.assertNotIn("retailer-b", sql)
        self.assertNotIn("branch-b", sql)

    def test_checkout_uses_customer_tenant_for_shared_super_admin_products(self):
        db = Mock()
        customer = SimpleNamespace(
            retailer_id="retailer-a",
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="customer"),
        )

        retailer_id = resolve_checkout_retailer_id(db, customer, [])

        self.assertEqual(retailer_id, "retailer-a")
        db.scalar.assert_not_called()

    def test_checkout_uses_customer_parent_for_older_tenant_link(self):
        db = Mock()
        customer = SimpleNamespace(
            retailer_id=None,
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="customer"),
        )

        self.assertEqual(resolve_checkout_retailer_id(db, customer, []), "retailer-a")
        db.scalar.assert_not_called()

    def test_checkout_prefers_explicit_product_retailer(self):
        db = Mock()
        customer = SimpleNamespace(
            retailer_id="retailer-a",
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="customer"),
        )

        self.assertEqual(
            resolve_checkout_retailer_id(db, customer, ["retailer-b", None]),
            "retailer-b",
        )
        db.scalar.assert_not_called()

    def test_checkout_rejects_multiple_product_retailers(self):
        db = Mock()
        customer = SimpleNamespace(retailer_id="retailer-a", parent_user_id="retailer-a")

        with self.assertRaises(HTTPException) as caught:
            resolve_checkout_retailer_id(db, customer, ["retailer-a", "retailer-b"])

        self.assertEqual(caught.exception.status_code, 409)

    def test_checkout_falls_back_to_configured_retailer_for_legacy_customer(self):
        db = Mock()
        db.scalar.return_value = SimpleNamespace(id="retailer-a", retailer_id=None)
        customer = SimpleNamespace(retailer_id=None, parent_user_id=None)

        self.assertEqual(resolve_checkout_retailer_id(db, customer, []), "retailer-a")
        db.scalar.assert_called_once()


    def test_retailer_sees_orders_by_product_owner_when_order_snapshot_is_legacy(self):
        db = Mock()
        retailer = SimpleNamespace(
            id="retailer-a",
            retailer_id=None,
            parent_user_id=None,
            role=SimpleNamespace(code="admin"),
        )

        query = select(RetailOrder.id).where(*order_scope_filters(db, retailer))
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("retail_orders.retailer_id IN ('retailer-a')", sql)
        self.assertIn("products.retailer_id IN ('retailer-a')", sql)
        self.assertIn("retail_order_items.order_id = retail_orders.id", sql)
        self.assertIn("retail_orders.retailer_id IS NULL", sql)

    def test_legacy_null_retailer_orders_are_scoped_by_buyer_tenant(self):
        db = Mock()
        retailer = SimpleNamespace(
            id="retailer-a",
            retailer_id="retailer-a",
            parent_user_id=None,
            role=SimpleNamespace(code="admin"),
        )
        query = select(RetailOrder.id).where(*order_scope_filters(db, retailer))
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("retail_orders.retailer_id IS NULL", sql)
        self.assertIn("users_1.retailer_id IN ('retailer-a')", sql)
        self.assertIn("users_1.parent_user_id IN ('retailer-a')", sql)
        self.assertIn("products.retailer_id IN ('retailer-a')", sql)

    def test_super_admin_order_scope_remains_global(self):
        db = Mock()
        super_admin = SimpleNamespace(
            id="super-admin",
            retailer_id=None,
            parent_user_id=None,
            role=SimpleNamespace(code="super_admin"),
        )

        self.assertEqual(order_scope_filters(db, super_admin), [])

    def test_orders_export_builds_valid_xlsx_container(self):
        from zipfile import ZipFile
        from io import BytesIO

        content = make_orders_xlsx(["Order", "Total"], [["MMZ-001", Decimal("125.50")]])
        self.assertTrue(content.startswith(b"PK"))
        with ZipFile(BytesIO(content)) as workbook:
            self.assertIn("xl/worksheets/sheet1.xml", workbook.namelist())
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("MMZ-001", sheet)
            self.assertIn("125.50", sheet)

    def test_order_status_events_have_transition_and_actor(self):
        self.assertEqual(RetailOrderStatusEvent.__tablename__, "retail_order_status_events")
        for column in ("order_id", "actor_user_id", "previous_status", "new_status", "note", "created_at"):
            self.assertIn(column, RetailOrderStatusEvent.__table__.columns)

    def test_issue_tracker_supports_customer_and_staff_conversation(self):
        self.assertEqual(CustomerIssue.__tablename__, "customer_issues")
        self.assertEqual(CustomerIssueMessage.__tablename__, "customer_issue_messages")
        self.assertIn("status", CustomerIssue.__table__.columns)
        self.assertIn("priority", CustomerIssue.__table__.columns)
        self.assertIn("is_internal", CustomerIssueMessage.__table__.columns)


    def test_retailer_and_staff_can_read_orders_without_optional_permission_override(self):
        db = Mock()
        for role_code in ("admin", "end_user"):
            user = SimpleNamespace(role=SimpleNamespace(code=role_code))
            self.assertIs(orders_view_access(user, db), user)
        db.scalar.assert_not_called()

    def test_legacy_staff_scope_includes_parent_retailers_canonical_tenant_id(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(
            id="retailer-account-id",
            retailer_id="retailer-root-id",
            role=SimpleNamespace(code="admin"),
        )
        db.scalars.return_value.all.return_value = []
        staff = SimpleNamespace(
            id="legacy-staff",
            retailer_id=None,
            parent_user_id="retailer-account-id",
            role=SimpleNamespace(code="end_user"),
        )

        query = select(RetailOrder.id).where(*order_scope_filters(db, staff))
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("retailer-account-id", sql)
        self.assertIn("retailer-root-id", sql)
        self.assertIn("retail_orders.retailer_id IN", sql)
        self.assertNotIn("unrelated-retailer", sql)


if __name__ == "__main__":
    unittest.main()
