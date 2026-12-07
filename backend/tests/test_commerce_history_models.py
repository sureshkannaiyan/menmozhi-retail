import unittest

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
