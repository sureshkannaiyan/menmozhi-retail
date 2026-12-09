import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.api import routes


class CustomerRegistrationOtpTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))

    @patch("app.api.routes.send_email", return_value=True)
    @patch("app.api.routes.secrets.randbelow", return_value=123456)
    def test_issue_otp_returns_server_resend_and_expiry_windows(self, _code, send_email):
        self.db.scalar.return_value = None

        result = routes.issue_otp(self.db, "customer@example.com", "verify_email", self.request)

        self.assertTrue(result["ok"])
        self.assertEqual(result["delivery_status"], "sent")
        self.assertEqual(result["resend_after_seconds"], routes.settings.OTP_RESEND_SECONDS)
        self.assertEqual(result["expires_in_seconds"], routes.settings.OTP_TTL_MINUTES * 60)
        self.db.add.assert_called_once()
        self.db.commit.assert_called_once()
        self.assertIn("verification code", send_email.call_args.args[1].lower())

    @patch("app.api.routes.send_email")
    def test_issue_otp_enforces_server_side_cooldown_with_retry_after(self, send_email):
        self.db.scalar.return_value = SimpleNamespace(
            created_at=datetime.now(timezone.utc) - timedelta(seconds=10)
        )

        with self.assertRaises(HTTPException) as raised:
            routes.issue_otp(self.db, "customer@example.com", "verify_email", self.request)

        self.assertEqual(raised.exception.status_code, 429)
        self.assertGreater(int(raised.exception.headers["Retry-After"]), 0)
        send_email.assert_not_called()
        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()

    @patch("app.api.routes.send_email", side_effect=HTTPException(503, "SMTP unavailable"))
    def test_failed_email_delivery_does_not_commit_an_otp_challenge(self, _send_email):
        self.db.scalar.return_value = None

        with self.assertRaises(HTTPException) as raised:
            routes.issue_otp(self.db, "customer@example.com", "verify_email", self.request)

        self.assertEqual(raised.exception.status_code, 503)
        self.db.add.assert_called_once()
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
