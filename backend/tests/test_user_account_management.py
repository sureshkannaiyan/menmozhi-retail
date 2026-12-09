import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.api.commerce import cod_is_available, has_variant_inventory


class UserAccountAndCheckoutRegressionTests(unittest.TestCase):
    def test_cart_variant_inventory_helper_builds_exists_query(self):
        db = Mock()
        db.scalar.return_value = True

        result = has_variant_inventory(db, "product-1", "variant-1")

        self.assertTrue(result)
        db.scalar.assert_called_once()

    def test_cart_variant_inventory_helper_handles_no_stock_rows(self):
        db = Mock()
        db.scalar.return_value = False

        self.assertFalse(has_variant_inventory(db, "product-1", "variant-1"))

    def test_cod_requires_retailer_and_product_enablement(self):
        product = SimpleNamespace(cod_enabled=True)
        self.assertTrue(cod_is_available({"cod_enabled": True}, product))
        self.assertFalse(cod_is_available({"cod_enabled": False}, product))
        product.cod_enabled = False
        self.assertFalse(cod_is_available({"cod_enabled": True}, product))

    def test_cod_defaults_to_application_setting_when_missing(self):
        from app.core.config import settings
        product = SimpleNamespace(cod_enabled=True)
        self.assertEqual(cod_is_available({}, product), bool(settings.COD_ENABLED))

    def test_soft_delete_fields_exist_in_user_model(self):
        from app.models import User
        for name in ("deleted_at", "deleted_by", "is_active_before_delete"):
            self.assertIn(name, User.__table__.columns)


if __name__ == "__main__":
    unittest.main()
