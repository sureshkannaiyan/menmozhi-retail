from io import BytesIO
from PIL import Image, ImageDraw, ImageFont


VIEW_PROMPTS = {
    "front": "Show the customer from the FRONT, preserving the front-facing camera pose and applying the garment naturally.",
    "back": "Show the customer from the BACK. Use the supplied back-facing customer photo as the pose and body reference. Apply the garment's back design faithfully.",
    "left": "Show the customer from the LEFT SIDE. Use the supplied left-profile customer photo as the pose and body reference. Apply the garment naturally.",
    "right": "Show the customer from the RIGHT SIDE. Use the supplied right-profile customer photo as the pose and body reference. Apply the garment naturally.",
}


def build_tryon_prompt(view: str, product=None, is_physical_garment: bool = False) -> str:
    """Make image roles explicit: edit the customer photo using the selected product as reference."""
    view_instruction = VIEW_PROMPTS.get(view)
    if not view_instruction:
        raise ValueError(f"Unsupported try-on view: {view}")
    product_name = str(getattr(product, "name", "") or "").strip()
    product_brand = str(getattr(product, "brand", "") or "").strip()
    product_description = str(getattr(product, "description", "") or "").strip()
    product_details = []
    if product_name:
        product_details.append(f"Selected catalogue item: {product_name}.")
    if product_brand:
        product_details.append(f"Item brand: {product_brand}.")
    if product_description:
        product_details.append(f"Item description: {product_description[:1200]}.")
    context = " ".join(product_details)
    garment_source = (
        "Image 2 is a physical-garment reference photograph. Identify the actual garment in it; ignore hands, people, hangers, packaging and background. "
        if is_physical_garment else
        "IMAGE 2 is the exact selected catalogue product reference. Match its visible colour, pattern, material, cut, embellishments and silhouette. "
    )
    return (
        "Create one photorealistic retail virtual try-on EDIT. IMAGE 1 is the customer's original photograph and is the required base canvas. "
        "IMAGE 2 is the selected item reference and is not the person to reproduce. "
        + garment_source
        + "You MUST visibly apply the item from IMAGE 2 to the person in IMAGE 1. Replace or add the corresponding clothing, jewellery or accessory on the customer, positioned naturally on the correct body area. "
        "The result must be a transformed version of IMAGE 1 with the selected item clearly visible; NEVER return IMAGE 1 unchanged, and never substitute a generic item. "
        "Preserve the customer's face, identity, skin tone, hair, body proportions, pose, camera angle and background. Keep the original person recognisably the same. "
        + view_instruction + " "
        + context
        + " Use only design details visible in the product reference; do not invent hidden patterns or logos. "
        "Make the item realistically fitted and scaled to the person. Do not add unrelated accessories, captions, watermarks or extra text."
    )


def add_brand_watermark(image_bytes: bytes) -> bytes:
    """Add a subtle Menmozhi wordmark in a bottom band after image generation."""
    image = Image.open(BytesIO(image_bytes)).convert("RGBA")
    width, height = image.size
    font_size = max(16, int(width * 0.022))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", font_size)
    except OSError:
        font = ImageFont.load_default()
    label = "MENMOZHI TECHNOLOGIES"
    text_box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), label, font=font)
    text_width = text_box[2] - text_box[0]
    text_height = text_box[3] - text_box[1]
    pad_x = max(12, int(width * 0.018))
    pad_y = max(8, int(width * 0.012))
    band_width = min(width - 16, text_width + pad_x * 2)
    band_height = text_height + pad_y * 2
    left = max(8, (width - band_width) // 2)
    top = max(8, height - band_height - max(10, int(height * 0.018)))
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        (left, top, left + band_width, top + band_height),
        radius=max(8, int(width * 0.012)),
        fill=(13, 38, 68, 150),
        outline=(255, 255, 255, 85),
        width=max(1, width // 900),
    )
    draw.text(
        (left + (band_width - text_width) // 2 - text_box[0], top + pad_y - text_box[1]),
        label,
        font=font,
        fill=(255, 255, 255, 245),
    )
    result = Image.alpha_composite(image, overlay).convert("RGB")
    buffer = BytesIO()
    result.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
