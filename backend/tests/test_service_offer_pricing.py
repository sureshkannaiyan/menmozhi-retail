import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.api.marketplace import service_pricing


class StoreWideServiceOfferTests(unittest.TestCase):
    def setUp(self):
        self.service = SimpleNamespace(
            tenant_id="tenant-1",
            price=Decimal("1000.00"),
            offer_enabled=False,
            offer_price=None,
            offer_starts_at=None,
            offer_ends_at=None,
        )
        self.defaults = {
            "enabled": True,
            "discount_percentage": "15",
            "starts_at": None,
            "ends_at": None,
        }

    @patch("app.api.marketplace.tenant_setting")
    def test_store_offer_applies_to_regular_service(self, setting):
        setting.return_value = self.defaults
        result = service_pricing(self.service, object())
        self.assertEqual(result["price"], Decimal("850.00"))
        self.assertEqual(result["offer_source"], "store")
        self.assertTrue(result["offer_active"])

    @patch("app.api.marketplace.tenant_setting")
    def test_active_individual_offer_overrides_store_offer(self, setting):
        setting.return_value = self.defaults
        self.service.offer_enabled = True
        self.service.offer_price = Decimal("700.00")
        result = service_pricing(self.service, object())
        self.assertEqual(result["price"], Decimal("700.00"))
        self.assertEqual(result["offer_source"], "service")

    @patch("app.api.marketplace.tenant_setting")
    def test_expired_store_offer_does_not_apply(self, setting):
        setting.return_value = {
            **self.defaults,
            "ends_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        }
        result = service_pricing(self.service, object())
        self.assertEqual(result["price"], Decimal("1000.00"))
        self.assertFalse(result["offer_active"])

    @patch("app.api.marketplace.tenant_setting")
    def test_disabled_store_offer_does_not_apply(self, setting):
        setting.return_value = {**self.defaults, "enabled": False}
        result = service_pricing(self.service, object())
        self.assertEqual(result["price"], Decimal("1000.00"))
        self.assertFalse(result["offer_active"])


if __name__ == "__main__":
    unittest.main()
