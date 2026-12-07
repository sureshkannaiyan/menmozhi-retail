from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

INPUT_IMAGE_PRICE = Decimal("1.30")
OUTPUT_IMAGE_PRICE = Decimal("5.00")
GST_RATE = Decimal("0.18")
CENT = Decimal("0.01")


def round_money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def tryon_credit_quote(input_images: int, output_images: int) -> dict:
    if input_images < 1 or input_images > 500 or output_images < 1 or output_images > 500:
        raise HTTPException(400, "Choose between 1 and 500 input images and 1 and 500 output images")
    subtotal = round_money(INPUT_IMAGE_PRICE * input_images + OUTPUT_IMAGE_PRICE * output_images)
    gst = round_money(subtotal * GST_RATE)
    total = round_money(subtotal + gst)
    return {
        "input_images": input_images,
        "output_images": output_images,
        "subtotal": str(subtotal),
        "gst_rate": "18%",
        "gst_amount": str(gst),
        "total_amount": str(total),
        "currency": "INR",
    }


def verify_captured_payment(purchase, payment: dict) -> str:
    """Validate a Razorpay capture against the immutable server-created purchase quote."""
    payment_id = str(payment.get("id") or "")
    expected_paise = int(Decimal(str(purchase.total_amount)) * 100)
    if not payment_id:
        raise ValueError("Razorpay response did not include a payment ID")
    if payment.get("order_id") != purchase.gateway_order_id:
        raise ValueError("Razorpay payment belongs to a different order")
    try:
        amount = int(payment.get("amount", -1))
    except (TypeError, ValueError):
        amount = -1
    if amount != expected_paise or payment.get("currency") != purchase.currency:
        raise ValueError("Razorpay payment amount or currency does not match the server quote")
    if payment.get("status") != "captured":
        raise ValueError("Razorpay payment is not captured")
    return payment_id


def apply_captured_image_credits(purchase, wallet, payment_id: str) -> bool:
    """Apply an already-verified purchase once. Returns False for same-payment replay."""
    if purchase.status == "captured":
        if purchase.gateway_payment_id == payment_id:
            return False
        raise ValueError("This purchase has already been credited using another payment")
    wallet.input_images_balance = int(wallet.input_images_balance or 0) + int(purchase.input_images)
    wallet.output_images_balance = int(wallet.output_images_balance or 0) + int(purchase.output_images)
    purchase.gateway_payment_id = payment_id
    purchase.status = "captured"
    from datetime import datetime, timezone
    purchase.paid_at = datetime.now(timezone.utc)
    return True


def calculate_purchased_reservation(paid_outputs: int, legacy_balance, input_balance: int, output_balance: int, inputs_per_output: int = 2) -> dict:
    """Use legacy credits first, then reserve the required source images and outputs per edit."""
    paid_outputs = max(0, int(paid_outputs))
    legacy_available = max(0, int(Decimal(str(legacy_balance or 0))))
    legacy_used = min(paid_outputs, legacy_available)
    purchased_outputs = paid_outputs - legacy_used
    inputs_per_output = max(1, int(inputs_per_output))
    purchased_inputs = purchased_outputs * inputs_per_output
    available_inputs = max(0, int(input_balance or 0))
    available_outputs = max(0, int(output_balance or 0))
    return {
        "legacy_used": legacy_used,
        "purchased_input_images": purchased_inputs,
        "purchased_output_images": purchased_outputs,
        "available_input_images": available_inputs,
        "available_output_images": available_outputs,
        "sufficient": available_inputs >= purchased_inputs and available_outputs >= purchased_outputs,
    }


def parse_image_counts(input_value, output_value) -> tuple[int, int]:
    """Reject booleans and fractional image counts instead of silently truncating them."""
    try:
        values=[]
        for raw in (input_value, output_value):
            if isinstance(raw, bool):
                raise ValueError
            parsed=Decimal(str(raw))
            if not parsed.is_finite() or parsed != parsed.to_integral_value():
                raise ValueError
            values.append(int(parsed))
    except (ValueError, TypeError, ArithmeticError):
        raise HTTPException(400, "Image counts must be whole numbers")
    input_images, output_images=values
    if not (1 <= input_images <= 500 and 1 <= output_images <= 500):
        raise HTTPException(400, "Choose between 1 and 500 input images and 1 and 500 output images")
    return input_images, output_images
