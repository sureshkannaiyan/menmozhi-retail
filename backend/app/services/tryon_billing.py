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
