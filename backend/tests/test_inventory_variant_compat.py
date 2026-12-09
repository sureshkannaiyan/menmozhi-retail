import unittest

from app.api.commerce import inventory_variant_bucket_id


class InventoryVariantCompatibilityTests(unittest.TestCase):
    def test_base_product_stock_is_used_when_no_variant_stock_is_configured(self):
        self.assertIsNone(inventory_variant_bucket_id("variant-1", False))

    def test_variant_stock_is_used_when_variant_inventory_exists(self):
        self.assertEqual(inventory_variant_bucket_id("variant-1", True), "variant-1")

    def test_variant_without_its_own_row_can_still_use_shared_base_stock(self):
        self.assertIsNone(inventory_variant_bucket_id("variant-2", False))

    def test_non_variant_product_always_uses_base_stock(self):
        self.assertIsNone(inventory_variant_bucket_id(None, True))


if __name__ == "__main__":
    unittest.main()
