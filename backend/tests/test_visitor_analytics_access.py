import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.analytics import visitor_trend


class VisitorAnalyticsAccessTests(unittest.TestCase):
    def test_customer_cannot_view_visitor_ip_analytics(self):
        user = SimpleNamespace(role=SimpleNamespace(code="customer"))
        with self.assertRaises(HTTPException) as context:
            visitor_trend(user=user, db=None)
        self.assertEqual(context.exception.status_code, 403)

    def test_staff_cannot_view_visitor_ip_analytics_without_admin_role(self):
        user = SimpleNamespace(role=SimpleNamespace(code="end_user"))
        with self.assertRaises(HTTPException) as context:
            visitor_trend(user=user, db=None)
        self.assertEqual(context.exception.status_code, 403)

    def test_manager_cannot_view_ip_address_analytics(self):
        user = SimpleNamespace(role=SimpleNamespace(code="manager"))
        with self.assertRaises(HTTPException) as context:
            visitor_trend(user=user, db=None)
        self.assertEqual(context.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
