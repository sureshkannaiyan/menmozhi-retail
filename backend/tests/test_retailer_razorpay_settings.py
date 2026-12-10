import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.billing import _public_gateway_status, _retailer_tenant_id
from app.models import BusinessSetting
from app.services.bootstrap import DEFAULT_ROLE_PERMISSIONS
from app.services.payment_accounts import retailer_credentials, save_retailer_credentials


class RetailerRazorpaySettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite+pysqlite:///:memory:")
        BusinessSetting.__table__.create(cls.engine)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()

    def test_retailer_credentials_are_encrypted_and_tenant_scoped(self):
        save_retailer_credentials(
            self.db,
            key_id="rzp_test_retailer_a",
            key_secret="retailer-a-secret",
            webhook_secret="retailer-a-webhook",
            retailer_id="retailer-a",
            mode="test",
        )
        row = self.db.scalar(
            select(BusinessSetting).where(
                BusinessSetting.key == "retailer_razorpay:retailer-a"
            )
        )
        self.assertIsNotNone(row)
        self.assertNotIn("retailer-a-secret", repr(row.value))
        self.assertNotIn("retailer-a-webhook", repr(row.value))

        credentials = retailer_credentials(self.db, "retailer-a")
        self.assertEqual(credentials["key_id"], "rzp_test_retailer_a")
        self.assertEqual(credentials["key_secret"], "retailer-a-secret")
        self.assertEqual(credentials["webhook_secret"], "retailer-a-webhook")

        with self.assertRaises(HTTPException) as caught:
            retailer_credentials(self.db, "retailer-b")
        self.assertEqual(caught.exception.status_code, 503)

    def test_public_status_never_includes_secret_values(self):
        save_retailer_credentials(
            self.db,
            key_id="rzp_test_retailer_a",
            key_secret="do-not-return-this-secret",
            webhook_secret="do-not-return-this-webhook",
            retailer_id="retailer-a",
            mode="test",
        )
        row = self.db.scalar(
            select(BusinessSetting).where(
                BusinessSetting.key == "retailer_razorpay:retailer-a"
            )
        )
        status = _public_gateway_status(row)
        self.assertTrue(status["configured"])
        self.assertTrue(status["secret_configured"])
        self.assertTrue(status["webhook_configured"])
        self.assertEqual(status["key_id"], "rzp_test_retailer_a")
        self.assertNotIn("key_secret", status)
        self.assertNotIn("webhook_secret", status)
        self.assertNotIn("do-not-return-this-secret", repr(status))

    def test_retailer_uses_its_own_tenant_id(self):
        retailer = SimpleNamespace(
            id="retailer-a",
            retailer_id=None,
            role=SimpleNamespace(code="admin"),
        )
        self.assertEqual(_retailer_tenant_id(self.db, retailer), "retailer-a")

    def test_staff_uses_assigned_retailer_id_and_requires_permission(self):
        staff = SimpleNamespace(
            id="staff-a",
            retailer_id=None,
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="end_user"),
        )
        with patch("app.api.billing.has_permission", return_value=True) as permission:
            self.assertEqual(_retailer_tenant_id(self.db, staff), "retailer-a")
        permission.assert_called_once_with(self.db, staff, "billing.configure")

        with patch("app.api.billing.has_permission", return_value=False):
            with self.assertRaises(HTTPException) as caught:
                _retailer_tenant_id(self.db, staff)
        self.assertEqual(caught.exception.status_code, 403)

    def test_customer_cannot_manage_retailer_payment_settings(self):
        customer = SimpleNamespace(
            id="customer-a",
            retailer_id="retailer-a",
            parent_user_id="retailer-a",
            role=SimpleNamespace(code="customer"),
        )
        with self.assertRaises(HTTPException) as caught:
            _retailer_tenant_id(self.db, customer)
        self.assertEqual(caught.exception.status_code, 403)

    def test_staff_default_role_includes_billing_configuration_permission(self):
        self.assertIn("billing.configure", DEFAULT_ROLE_PERMISSIONS["end_user"])


if __name__ == "__main__":
    unittest.main()
