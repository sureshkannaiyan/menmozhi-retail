"""Regression tests for server-managed platform Razorpay configuration.

Retailers and dashboard users must not configure gateway credentials. The platform
uses only environment-backed Menmozhi Razorpay settings (with legacy env fallback).
"""
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.api import billing
from app.core.config import settings
from app.services.payment_accounts import menmozhi_credentials


class RazorpayConfigurationTests(unittest.TestCase):
    def test_legacy_billing_router_exposes_no_user_facing_routes(self):
        self.assertEqual(billing.router.routes, [])

    def test_platform_credentials_prefer_menmozhi_environment_values(self):
        db = Mock()
        with (
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_ID", "rzp_live_platform"),
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_SECRET", "platform-secret"),
            patch.object(settings, "MENMOZHI_RAZORPAY_WEBHOOK_SECRET", "platform-webhook"),
            patch.object(settings, "RAZORPAY_KEY_ID", "rzp_test_legacy"),
            patch.object(settings, "RAZORPAY_KEY_SECRET", "legacy-secret"),
            patch.object(settings, "RAZORPAY_WEBHOOK_SECRET", "legacy-webhook"),
        ):
            credentials = menmozhi_credentials(db)

        self.assertEqual(credentials["key_id"], "rzp_live_platform")
        self.assertEqual(credentials["key_secret"], "platform-secret")
        self.assertEqual(credentials["webhook_secret"], "platform-webhook")
        self.assertEqual(credentials["mode"], "live")
        db.assert_not_called()

    def test_platform_credentials_support_legacy_environment_fallback(self):
        with (
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_ID", ""),
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_SECRET", ""),
            patch.object(settings, "MENMOZHI_RAZORPAY_WEBHOOK_SECRET", ""),
            patch.object(settings, "RAZORPAY_KEY_ID", "rzp_test_legacy"),
            patch.object(settings, "RAZORPAY_KEY_SECRET", "legacy-secret"),
            patch.object(settings, "RAZORPAY_WEBHOOK_SECRET", "legacy-webhook"),
        ):
            credentials = menmozhi_credentials()

        self.assertEqual(credentials["key_id"], "rzp_test_legacy")
        self.assertEqual(credentials["key_secret"], "legacy-secret")
        self.assertEqual(credentials["webhook_secret"], "legacy-webhook")
        self.assertEqual(credentials["mode"], "test")

    def test_missing_platform_environment_credentials_return_service_unavailable(self):
        with (
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_ID", ""),
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_SECRET", ""),
            patch.object(settings, "MENMOZHI_RAZORPAY_WEBHOOK_SECRET", ""),
            patch.object(settings, "RAZORPAY_KEY_ID", ""),
            patch.object(settings, "RAZORPAY_KEY_SECRET", ""),
            patch.object(settings, "RAZORPAY_WEBHOOK_SECRET", ""),
        ):
            with self.assertRaises(HTTPException) as caught:
                menmozhi_credentials()

        self.assertEqual(caught.exception.status_code, 503)

    def test_invalid_platform_key_id_is_rejected(self):
        with (
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_ID", "invalid-key"),
            patch.object(settings, "MENMOZHI_RAZORPAY_KEY_SECRET", "platform-secret"),
            patch.object(settings, "MENMOZHI_RAZORPAY_WEBHOOK_SECRET", ""),
            patch.object(settings, "RAZORPAY_KEY_ID", ""),
            patch.object(settings, "RAZORPAY_KEY_SECRET", ""),
            patch.object(settings, "RAZORPAY_WEBHOOK_SECRET", ""),
        ):
            with self.assertRaises(HTTPException) as caught:
                menmozhi_credentials()

        self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
