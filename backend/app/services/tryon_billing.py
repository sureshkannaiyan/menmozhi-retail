from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

INPUT_IMAGE_PRICE = Decimal("1.30")
OUTPUT_IMAGE_PRICE = Decimal("5.00")
GST_RATE = Decimal("0.18")
CENT = Decimal("0.01")


def round_money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def tryon_credit_quote(input_images: int, output_images: int, *,
                       input_image_price: Decimal | str | None = None,
                       output_image_price: Decimal | str | None = None,
                       gst_rate: Decimal | str = GST_RATE,
                       model: str | None = None) -> dict:
    if input_images < 1 or input_images > 500 or output_images < 1 or output_images > 500:
        raise HTTPException(400, "Choose between 1 and 500 input images and 1 and 500 output images")
    input_price = Decimal(str(INPUT_IMAGE_PRICE if input_image_price is None else input_image_price))
    output_price = Decimal(str(OUTPUT_IMAGE_PRICE if output_image_price is None else output_image_price))
    tax_rate = Decimal(str(gst_rate))
    if not input_price.is_finite() or not output_price.is_finite() or not tax_rate.is_finite() or min(input_price, output_price, tax_rate) < 0 or tax_rate > 1:
        raise HTTPException(503, "AI image pricing is invalid. Ask Super Admin to update image pricing.")
    subtotal = round_money(input_price * input_images + output_price * output_images)
    gst = round_money(subtotal * tax_rate)
    total = round_money(subtotal + gst)
    result = {
        "input_images": input_images,
        "output_images": output_images,
        "input_image_price": str(round_money(input_price)),
        "output_image_price": str(round_money(output_price)),
        "subtotal": str(subtotal),
        "gst_rate": f"{(tax_rate * 100).normalize()}%",
        "gst_amount": str(gst),
        "total_amount": str(total),
        "currency": "INR",
    }
    if model:
        result["model"] = model
    return result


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
