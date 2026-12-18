import unittest
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException

from app.services.tryon_billing import tryon_credit_quote, verify_captured_payment, apply_captured_image_credits, calculate_purchased_reservation, parse_image_counts
from app.services.guest_sessions import new_guest_token, guest_token_digest
from app.services.privacy import validate_registration_photo_consents


class TryOnCreditPricingTests(unittest.TestCase):
    def test_quote_charges_flat_output_price_and_does_not_bill_source_images(self):
        quote = tryon_credit_quote(2, 3)
        self.assertEqual(quote["subtotal"], "3.60")
        self.assertEqual(quote["gst_rate"], "18%")
        self.assertEqual(quote["gst_amount"], "0.65")
        self.assertEqual(quote["total_amount"], "4.25")
        self.assertNotIn("input_unit_price", quote)
        self.assertNotIn("output_unit_price", quote)

    def test_quote_rounds_money_to_two_places(self):
        quote = tryon_credit_quote(1, 1)
        self.assertEqual(quote["subtotal"], "1.20")
        self.assertEqual(quote["gst_amount"], "0.22")
        self.assertEqual(quote["total_amount"], "1.42")

    def test_quote_rejects_zero_and_excessive_counts(self):
        with self.assertRaises(HTTPException) as context:
            tryon_credit_quote(0, 1)
        self.assertEqual(context.exception.status_code, 400)
        with self.assertRaises(HTTPException) as context:
            tryon_credit_quote(1, 501)
        self.assertEqual(context.exception.status_code, 400)


    def test_parse_image_counts_rejects_fractional_and_boolean_values(self):
        self.assertEqual(parse_image_counts("2", "3"), (2, 3))
        for values in ((1.5, 2), (True, 2), ("1.25", 2), (None, 2)):
            with self.assertRaises(HTTPException) as context:
                parse_image_counts(*values)
            self.assertEqual(context.exception.status_code, 400)


    def test_two_input_images_are_reserved_for_each_paid_output(self):
        from app.services.tryon_billing import calculate_purchased_reservation
        reservation = calculate_purchased_reservation(3, Decimal("1"), 4, 2)
        self.assertEqual(reservation["legacy_used"], 1)
        self.assertEqual(reservation["purchased_input_images"], 4)
        self.assertEqual(reservation["purchased_output_images"], 2)
        self.assertTrue(reservation["sufficient"])

    def test_insufficient_input_or_output_balance_is_reported_separately(self):
        reservation = calculate_purchased_reservation(2, Decimal("0"), 3, 2)
        self.assertEqual(reservation["purchased_input_images"], 4)
        self.assertEqual(reservation["purchased_output_images"], 2)
        self.assertFalse(reservation["sufficient"])

    def test_single_image_physical_tryon_reserves_one_input_per_output(self):
        reservation = calculate_purchased_reservation(
            3, Decimal("0"), 3, 3, inputs_per_output=1
        )
        self.assertEqual(reservation["purchased_input_images"], 3)
        self.assertEqual(reservation["purchased_output_images"], 3)
        self.assertTrue(reservation["sufficient"])

    def test_catalogue_tryon_defaults_to_two_inputs_per_output(self):
        reservation = calculate_purchased_reservation(2, Decimal("0"), 4, 2)
        self.assertEqual(reservation["purchased_input_images"], 4)
        self.assertEqual(reservation["purchased_output_images"], 2)


class GuestSessionTokenTests(unittest.TestCase):
    def test_guest_tokens_are_high_entropy_and_isolated(self):
        first = new_guest_token()
        second = new_guest_token()
        self.assertNotEqual(first, second)
        self.assertNotEqual(guest_token_digest(first), guest_token_digest(second))

    def test_digest_is_deterministic_but_not_raw_token(self):
        token = new_guest_token()
        digest = guest_token_digest(token)
        self.assertEqual(digest, guest_token_digest(token))
        self.assertEqual(len(digest), 64)
        self.assertNotEqual(digest, token)

    def test_short_or_empty_token_is_rejected(self):
        for token in ("", "short"):
            with self.assertRaises(ValueError):
                guest_token_digest(token)


class RegistrationPrivacyTests(unittest.TestCase):
    def test_registration_requires_both_consents(self):
        self.assertEqual(validate_registration_photo_consents(True, True), (True, True))

    def test_registration_rejects_processing_consent_false(self):
        with self.assertRaises(ValueError):
            validate_registration_photo_consents(False, True)

    def test_registration_rejects_storage_consent_false(self):
        with self.assertRaises(ValueError):
            validate_registration_photo_consents(True, False)

    def test_registration_requires_explicit_boolean_values(self):
        with self.assertRaises(ValueError):
            validate_registration_photo_consents(None, True)


class CapturedPaymentTests(unittest.TestCase):
    def make_purchase(self):
        return SimpleNamespace(
            id="purchase-1",
            gateway_order_id="order_123",
            total_amount=Decimal("20.77"),
            currency="INR",
            input_images=2,
            output_images=3,
            status="created",
            gateway_payment_id=None,
            paid_at=None,
        )

    def make_wallet(self):
        return SimpleNamespace(
            input_images_balance=0,
            output_images_balance=0,
        )

    def payment(self, **changes):
        value = {"id":"pay_123","order_id":"order_123","amount":425,"currency":"INR","status":"captured"}
        value.update(changes)
        return value

    def test_payment_requires_exact_server_order_amount_and_capture(self):
        purchase=self.make_purchase()
        self.assertEqual(verify_captured_payment(purchase,self.payment()),"pay_123")
        for invalid in (
            self.payment(amount=100),
            self.payment(order_id="order_other"),
            self.payment(status="authorized"),
            self.payment(currency="USD"),
        ):
            with self.assertRaises(ValueError):
                verify_captured_payment(purchase,invalid)

    def test_credit_allocation_is_idempotent(self):
        purchase=self.make_purchase()
        wallet=self.make_wallet()
        self.assertTrue(apply_captured_image_credits(purchase,wallet,"pay_123"))
        self.assertEqual(wallet.input_images_balance,2)
        self.assertEqual(wallet.output_images_balance,3)
        self.assertFalse(apply_captured_image_credits(purchase,wallet,"pay_123"))
        self.assertEqual(wallet.input_images_balance,2)
        self.assertEqual(wallet.output_images_balance,3)

    def test_different_payment_cannot_reapply_same_purchase(self):
        purchase=self.make_purchase()
        wallet=self.make_wallet()
        apply_captured_image_credits(purchase,wallet,"pay_123")
        with self.assertRaises(ValueError):
            apply_captured_image_credits(purchase,wallet,"pay_other")


if __name__ == "__main__":
    unittest.main()
