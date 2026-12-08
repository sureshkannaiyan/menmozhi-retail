import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from app.api.commerce import record_order_activity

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

    def test_conversion_event_names_fit_activity_column(self):
        for event_name in ("tryon_clicked", "checkout_started", "cod_opted",
                           "payment_failed", "payment_abandoned", "purchase_succeeded"):
            self.assertLessEqual(len(event_name), CommerceActivityEvent.__table__.c.event_type.type.length)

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


if __name__ == "__main__":
    unittest.main()
