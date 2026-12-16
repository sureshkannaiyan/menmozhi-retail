from io import BytesIO
from PIL import Image, ImageDraw, ImageFont


VIEW_PROMPTS = {
    "front": "Show the customer from the FRONT, preserving the front-facing camera pose and applying the garment naturally.",
    "back": "Show the customer from the BACK. Use the supplied back-facing customer photo as the pose and body reference. Apply the garment's back design faithfully.",
    "left": "Show the customer from the LEFT SIDE. Use the supplied left-profile customer photo as the pose and body reference. Apply the garment naturally.",
    "right": "Show the customer from the RIGHT SIDE. Use the supplied right-profile customer photo as the pose and body reference. Apply the garment naturally.",
}


def build_tryon_prompt(view: str, product=None, is_physical_garment: bool = False, physical_garment_in_same_image: bool = False, body_measurements: dict | None = None) -> str:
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
    measurement_instruction = ""
    if isinstance(body_measurements, dict):
        values = body_measurements.get("measurements") or {}
        unit = str(body_measurements.get("unit") or "cm").lower()
        allowed = {
            "height": "Height", "chest_circumference": "Chest circumference",
            "waist_circumference": "Waist circumference", "hip_circumference": "Hip circumference",
            "arm_length": "Arm length", "upper_arm_circumference": "Upper-arm circumference",
            "wrist_circumference": "Wrist circumference", "leg_length": "Leg length",
            "thigh_circumference": "Thigh circumference", "calf_circumference": "Calf circumference",
            "ankle_circumference": "Ankle circumference",
        }
        supplied = []
        for key, label in allowed.items():
            value = values.get(key)
            if value is not None:
                try:
                    number = float(value)
                    if 1 <= number <= 300:
                        supplied.append(f"{label}: {number:g} {unit}")
                except (TypeError, ValueError):
                    continue
        if supplied:
            measurement_instruction = (
                " CUSTOMER-PROVIDED BODY MEASUREMENTS (use as fit and scale guidance): "
                + "; ".join(supplied) + ". "
                "Use each supplied value as a real-world dimensional constraint for garment scale and fit: chest circumference guides torso/chest fit; waist circumference guides waist fit; hip circumference guides hip/seat fit; arm and upper-arm measurements guide sleeve length and ease; wrist circumference guides cuff fit; leg length guides trouser length; thigh, calf and ankle circumferences guide lower-body fit. Height guides overall garment scale and length. Account for normal wearing ease rather than making the garment skin-tight. Preserve the customer's actual visible body shape and proportions; do not slim, enlarge, reshape, retouch or otherwise alter their body to force a fit. "
                "Keep the person's actual visible body shape and proportions; do not slim, enlarge, reshape, beautify or otherwise alter their body to force a fit. "
                "Do not print, annotate or display measurement values in the image. Measurements are private fitting guidance only. "
            )
    garment_measurements = getattr(product, "attributes", None) if product is not None else None
    garment_measurements = garment_measurements.get("garment_measurements") if isinstance(garment_measurements, dict) else None
    if isinstance(garment_measurements, dict):
        unit = str(garment_measurements.get("unit") or "cm")
        labels = {"chest":"Chest","waist":"Waist","hip":"Hip","garment_length":"Garment length",
                  "sleeve_length":"Sleeve length","sleeve_circumference":"Sleeve circumference",
                  "trouser_length":"Trouser length","thigh_width":"Thigh width","leg_opening":"Leg opening"}
        garment_values = [f"{labels[k]}: {v} {unit}" for k,v in garment_measurements.items() if k in labels and v not in (None, "")]
        if garment_values:
            measurement_instruction += (" CATALOGUE GARMENT MEASUREMENTS: " + "; ".join(garment_values)
                + ". Treat these as actual catalogue garment dimensions, not body measurements. Compare garment dimensions with the customer's supplied body measurements to guide realistic fit and ease. If a garment dimension is smaller than the corresponding body measurement, do not force an impossible fit or alter the person's body; represent a natural, realistic fit while preserving the garment design and construction. ")
    if physical_garment_in_same_image:
        garment_source = (
            "IMAGE 1 contains BOTH the customer and the physical garment/accessory they are holding or presenting. "
            "Use the visible item inside this same photograph as the garment reference; do not expect a second image. "
            "Identify the real item being shown while preserving the customer's hands and body pose as needed to understand its shape. "
            "Do not mistake hands, the customer's clothing, background objects, packaging or hangers for the item. "
            "Determine the correct wearing position from the item category: clothing belongs on the matching body area; "
            "earrings on the ears, necklaces on the neck, bangles/bracelets on the wrists, rings on the fingers, and hair/head accessories on the head. "
            "If the item is held near the head, shoulder, neck or wrist, place it naturally on the corresponding wearing area. "
            "Match only visible colour, material, pattern, shape and embellishments; do not invent hidden details. "
        )
    elif is_physical_garment:
        garment_source = (
            "Image 2 is a physical-garment reference photograph. Identify the actual garment in it; ignore hands, people, hangers, packaging and background. "
        )
    else:
        garment_source = (
            "IMAGE 2 is the exact selected catalogue product reference. Match its visible colour, pattern, material, cut, embellishments and silhouette. "
        )
    role_intro = (
        "Create one photorealistic retail virtual try-on EDIT. IMAGE 1 is the customer's original photograph and is the required base canvas. "
        if not physical_garment_in_same_image else
        "Create one photorealistic retail virtual try-on EDIT using the customer's single original photograph as the base canvas and physical-item reference. "
    )
    item_instruction = (
        "You MUST visibly apply the item identified within IMAGE 1 to the person in IMAGE 1, transforming the visible held item into a naturally worn item on the correct body area. "
        if physical_garment_in_same_image else
        "You MUST visibly apply the item from IMAGE 2 to the person in IMAGE 1. Replace or add the corresponding clothing, jewellery or accessory on the customer, positioned naturally on the correct body area. "
    )
    return (
        role_intro
        + ("IMAGE 2 is the selected item reference and is not the person to reproduce. " if not physical_garment_in_same_image else "")
        + garment_source
        + item_instruction
        + "The result must be a transformed version of IMAGE 1 with the selected item clearly visible; NEVER return IMAGE 1 unchanged, and never substitute a generic item. "
        "Preserve the customer's face, identity, skin tone, hair, body proportions, pose and camera angle. Keep the original person recognisably the same. "
        "Remove or replace the original room/background with a clean premium boutique fitting-room studio backdrop: soft powder-blue fading into warm ivory, subtle diffused daylight, gentle depth and natural contact shadows. "
        "Keep the background calm and uncluttered; do not retain shelves, curtains, household objects, mirrors, cables or room details from the source photo. Blend hair, fabric and body edges naturally without halos or cut-out artifacts. "
        + view_instruction + " "
        + context
        + measurement_instruction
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
