import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.api import routes, commerce
from app.core.security import digest_value


class CustomerRegistrationOtpTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))

    @patch("app.api.routes.issue_otp", side_effect=HTTPException(503, "SMTP unavailable"))
    @patch("app.api.routes.check_captcha")
    @patch("app.api.commerce.validate_registration_photo_consents", return_value=(True, True))
    @patch("app.core.security.hash_password", return_value="hashed-password")
    @patch("app.core.security.validate_customer_password", return_value=True)
    def test_registration_keeps_account_in_verification_flow_when_smtp_fails(
        self, _password_strength, _hash_password, _consents, _captcha, _issue_otp
    ):
        retailer = SimpleNamespace(id="retailer-1", owner_user_id="retailer-1", slug="retailer-one", status="active", retailer_id="retailer-1")
        self.db.scalar.side_effect = [None, SimpleNamespace(id="customer-role"), retailer]
        request = SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            headers={"user-agent": "OTP test"},
        )
        payload = {
            "email": "customer@example.com",
            "tenant_slug": "retailer-one",
            "full_name": "Customer Example",
            "password": "Strong1!a",
            "confirm_password": "Strong1!a",
            "phone": "9876543210",
            "captcha_id": "captcha-id",
            "captcha_answer": "8",
            "ai_photo_processing_consent": True,
            "photo_server_storage_consent": True,
        }

        result = commerce.customer_register(payload, request, self.db)

        self.assertTrue(result["created"])
        created_user = self.db.add.call_args_list[0].args[0]
        self.assertEqual(created_user.parent_user_id, "retailer-1")
        self.assertEqual(created_user.retailer_id, "retailer-1")
        self.assertEqual(created_user.tenant_id, "retailer-1")

        self.assertEqual(result["verification"]["delivery_status"], "failed")
        self.assertEqual(result["verification"]["resend_after_seconds"], 0)
        self.db.commit.assert_called_once()
        self.db.rollback.assert_called_once()

    def test_registration_rejects_password_outside_customer_policy(self):
        payload = {
            "email": "customer@example.com",
            "full_name": "Customer Example",
            "phone": "9876543210",
            "password": "Short1!",
            "confirm_password": "Short1!",
        }
        with self.assertRaises(HTTPException) as raised:
            commerce.validate_customer_registration_fields(payload)
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("8–15 characters", raised.exception.detail)

    def test_registration_requires_matching_confirm_password(self):
        payload = {
            "email": "customer@example.com",
            "full_name": "Customer Example",
            "phone": "9876543210",
            "password": "Strong1!a",
            "confirm_password": "Different1!",
        }
        with self.assertRaises(HTTPException) as raised:
            commerce.validate_customer_registration_fields(payload)
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("do not match", raised.exception.detail)

    def test_customer_password_accepts_only_8_to_15_with_required_classes(self):
        from app.core.security import validate_customer_password, validate_password_strength

        self.assertTrue(validate_customer_password("Strong1!a"))
        self.assertFalse(validate_customer_password("Short1!"))
        self.assertFalse(validate_customer_password("LongPassword123!"))
        self.assertTrue(validate_password_strength("StrongPassword123!"))
        self.assertFalse(validate_password_strength("Strong1!a"))

    def test_captcha_accepts_localized_decimal_digits(self):
        challenge = SimpleNamespace(
            consumed_at=None,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            answer_hash=digest_value("7"),
        )
        self.db.get.return_value = challenge

        routes.check_captcha(self.db, "challenge-id", "٧")

        self.assertIsNotNone(challenge.consumed_at)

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


    @patch("app.api.routes.logger.warning")
    @patch("app.api.routes.send_email", return_value=True)
    @patch("app.api.routes.secrets.randbelow", return_value=123456)
    def test_issue_otp_logs_email_code_and_purpose_when_enabled(
        self, _code, _send_email, terminal_log
    ):
        self.db.scalar.return_value = None
        expected_purposes = {
            "verify_email": "ACCOUNT_CREATION / EMAIL_VERIFICATION",
            "password_reset": "PASSWORD_RESET",
            "profile_password_change": "ACCOUNT_MODIFICATION / PASSWORD_CHANGE",
        }

        with patch.object(routes.settings, "OTP_TERMINAL_LOG_ENABLED", True):
            for purpose, label in expected_purposes.items():
                with self.subTest(purpose=purpose):
                    routes.issue_otp(self.db, "customer@example.com", purpose, self.request)
                    terminal_log.assert_called_once()
                    logged = " ".join(str(value) for value in terminal_log.call_args.args)
                    self.assertIn("OTP GENERATED", logged)
                    self.assertIn(label, logged)
                    self.assertIn("customer@example.com", logged)
                    self.assertIn("123456", logged)
                    terminal_log.reset_mock()

    @patch("app.api.routes.logger.warning")
    @patch("app.api.routes.send_email", return_value=True)
    @patch("app.api.routes.secrets.randbelow", return_value=123456)
    def test_issue_otp_does_not_log_when_terminal_logging_is_disabled(
        self, _code, _send_email, terminal_log
    ):
        self.db.scalar.return_value = None

        with patch.object(routes.settings, "OTP_TERMINAL_LOG_ENABLED", False):
            routes.issue_otp(
                self.db, "customer@example.com", "password_reset", self.request
            )

        terminal_log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
