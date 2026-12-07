import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import WebhookEvent
from app.services.webhook_events import begin_webhook, event_identity, finish_webhook


class WebhookEventLedgerTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        WebhookEvent.__table__.create(self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_exact_duplicate_is_ignored_after_success(self):
        raw = b'{"event":"payment.captured","id":"pay_123"}'
        event_id, digest = event_identity(raw)
        row, duplicate = begin_webhook(self.db, "razorpay", event_id, "payment.captured", digest)
        self.assertFalse(duplicate)
        finish_webhook(self.db, row, "processed")

        replay, duplicate = begin_webhook(self.db, "razorpay", event_id, "payment.captured", digest)
        self.assertTrue(duplicate)
        self.assertEqual(replay.status, "processed")
        self.assertEqual(replay.attempts, 1)

    def test_failed_event_can_be_retried(self):
        raw = b'{"event":"refund.processed","id":"rfnd_123"}'
        event_id, digest = event_identity(raw, "evt_refund_123")
        row, duplicate = begin_webhook(self.db, "razorpay", event_id, "refund.processed", digest)
        self.assertFalse(duplicate)
        finish_webhook(self.db, row, "failed", "local refund row not available")

        retry, duplicate = begin_webhook(self.db, "razorpay", event_id, "refund.processed", digest)
        self.assertFalse(duplicate)
        self.assertEqual(retry.attempts, 2)
        self.assertEqual(retry.status, "received")
        self.assertIsNone(retry.error_message)

    def test_raw_payload_is_not_stored(self):
        raw = b'{"customer_phone":"private","event":"payment.captured"}'
        event_id, digest = event_identity(raw)
        row, _ = begin_webhook(self.db, "razorpay", event_id, "payment.captured", digest)
        self.assertEqual(row.payload_hash, digest)
        self.assertFalse(hasattr(row, "raw_payload"))


if __name__ == "__main__":
    unittest.main()
