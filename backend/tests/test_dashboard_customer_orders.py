import unittest
from decimal import Decimal
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.commerce import build_admin_order_query, orders_view_access
from app.core.database import Base
from app.models import (
    Role, User, Branch, Product, RetailOrder, RetailOrderItem,
    Inventory, OrderInventoryReservation, UserBranchAccess,
)


class DashboardCustomerOrderVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

        self.roles = {
            code: Role(id=f"role-{code}", code=code, name=code)
            for code in ("super_admin", "admin", "end_user", "staff", "manager", "customer")
        }
        self.db.add_all(self.roles.values())
        self.db.flush()

        self.retailer_a = User(
            id="retailer-a", email="retailer-a@example.test", full_name="Retailer A",
            password_hash="x", role=self.roles["admin"], retailer_id="retailer-a",
        )
        self.retailer_b = User(
            id="retailer-b", email="retailer-b@example.test", full_name="Retailer B",
            password_hash="x", role=self.roles["admin"], retailer_id="retailer-b",
        )
        self.customer_a = User(
            id="customer-a", email="customer-a@example.test", full_name="Customer A",
            password_hash="x", role=self.roles["customer"], retailer_id="retailer-a",
            parent_user_id="retailer-a",
        )
        self.customer_b = User(
            id="customer-b", email="customer-b@example.test", full_name="Customer B",
            password_hash="x", role=self.roles["customer"], retailer_id="retailer-b",
            parent_user_id="retailer-b",
        )
        self.staff_a = User(
            id="staff-a", email="staff-a@example.test", full_name="Staff A",
            password_hash="x", role=self.roles["staff"], retailer_id="retailer-a",
            parent_user_id="retailer-a",
        )
        self.legacy_staff_a = User(
            id="legacy-staff-a", email="legacy-staff-a@example.test", full_name="Legacy Staff A",
            password_hash="x", role=self.roles["manager"], retailer_id=None,
            parent_user_id="retailer-a",
        )
        self.super_admin = User(
            id="root", email="root@example.test", full_name="Super Admin",
            password_hash="x", role=self.roles["super_admin"],
        )
        self.branch_a = Branch(
            id="branch-a", code="A", retailer_id="retailer-a", name="Branch A",
        )
        self.branch_b = Branch(
            id="branch-b", code="B", retailer_id="retailer-b", name="Branch B",
        )
        self.product_a = Product(
            id="product-a", sku="A-001", name="Retailer A Product",
            retailer_id="retailer-a", selling_price=Decimal("100.00"),
            tax_rate=Decimal("0"), status="approved", is_published=True,
            created_by="retailer-a", updated_by="retailer-a",
        )
        self.product_b = Product(
            id="product-b", sku="B-001", name="Retailer B Product",
            retailer_id="retailer-b", selling_price=Decimal("200.00"),
            tax_rate=Decimal("0"), status="approved", is_published=True,
            created_by="retailer-b", updated_by="retailer-b",
        )
        self.db.add_all([
            self.retailer_a, self.retailer_b, self.customer_a, self.customer_b,
            self.staff_a, self.legacy_staff_a, self.super_admin,
            self.branch_a, self.branch_b, self.product_a, self.product_b,
        ])
        self.db.flush()
        self.db.add(UserBranchAccess(user_id="staff-a", branch_id="branch-a"))

        self._add_order("order-a", self.customer_a, self.product_a, "retailer-a", "branch-a")
        self._add_order("order-b", self.customer_b, self.product_b, "retailer-b", "branch-b")
        # Historical order with no retailer snapshot; the linked buyer identifies tenant A.
        self._add_order("legacy-buyer-a", self.customer_a, self.product_a, None, None)
        # Historical order whose buyer and product are shared/ambiguous, but its branch is tenant A.
        self._add_order("legacy-branch-a", self.customer_b, self.product_b, None, "branch-a")
        # Multi-branch allocation can leave RetailOrder.branch_id NULL. Resolve that
        # legacy order from its inventory reservation's branch.
        self._add_order("legacy-reservation-a", self.customer_b, self.product_b, None, None)
        inventory = Inventory(
            id="inventory-a", product_id="product-b", branch_id="branch-a",
            quantity=4, reserved_quantity=1,
        )
        self.db.add(inventory)
        self.db.flush()
        self.db.add(OrderInventoryReservation(
            id="reservation-a", order_id="legacy-reservation-a",
            inventory_id="inventory-a", quantity=1, status="reserved",
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _add_order(self, order_id, customer, product, retailer_id, branch_id):
        order = RetailOrder(
            id=order_id, order_number=f"MMZ-{order_id.upper()}",
            user_id=customer.id, retailer_id=retailer_id, branch_id=branch_id,
            status="confirmed", payment_status="pending", payment_method="cod",
            address_snapshot={"recipient_name": customer.full_name, "phone": "9000000000"},
            subtotal=Decimal("100.00"), discount=Decimal("0.00"),
            tax_amount=Decimal("0.00"), shipping_amount=Decimal("0.00"),
            total=Decimal("100.00"), currency="INR",
            idempotency_key=f"idem-{order_id}",
        )
        self.db.add(order)
        self.db.add(RetailOrderItem(
            id=f"item-{order_id}", order_id=order_id, product_id=product.id,
            sku=product.sku, product_name=product.name, quantity=1,
            unit_price=Decimal("100.00"), tax_rate=Decimal("0.00"),
            tax_amount=Decimal("0.00"), line_total=Decimal("100.00"),
        ))

    def _visible_order_ids(self, user):
        rows = self.db.execute(
            build_admin_order_query(self.db, user).order_by(RetailOrder.id)
        ).all()
        return {order.id for order, customer in rows}

    def test_retailer_dashboard_query_returns_own_and_safely_resolved_legacy_orders(self):
        visible = self._visible_order_ids(self.retailer_a)
        self.assertEqual(
            visible,
            {"order-a", "legacy-buyer-a", "legacy-branch-a", "legacy-reservation-a"},
        )
        self.assertNotIn("order-b", visible)

    def test_staff_and_legacy_manager_dashboard_queries_return_retailer_orders(self):
        self.assertIn("order-a", self._visible_order_ids(self.staff_a))
        self.assertIn("legacy-buyer-a", self._visible_order_ids(self.staff_a))
        self.assertNotIn("order-b", self._visible_order_ids(self.staff_a))

        self.assertIn("order-a", self._visible_order_ids(self.legacy_staff_a))
        self.assertIn("legacy-buyer-a", self._visible_order_ids(self.legacy_staff_a))
        self.assertNotIn("order-b", self._visible_order_ids(self.legacy_staff_a))

    def test_super_admin_remains_global(self):
        self.assertEqual(
            self._visible_order_ids(self.super_admin),
            {"order-a", "order-b", "legacy-buyer-a", "legacy-branch-a", "legacy-reservation-a"},
        )

    def test_current_and_legacy_staff_roles_can_read_orders_without_role_permission_rows(self):
        for user in (self.staff_a, self.legacy_staff_a):
            with self.subTest(role=user.role.code):
                self.assertIs(orders_view_access(user, self.db), user)


if __name__ == "__main__":
    unittest.main()
