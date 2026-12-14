"""Consistent, responsive-friendly image optimisation for marketplace uploads.

Outputs high-quality WebP, preserves transparency, caps the longest edge at
1920px and iteratively targets a file size below 1 MB.
"""
from io import BytesIO
from PIL import Image, ImageOps
from fastapi import HTTPException

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_OUTPUT_BYTES = 950 * 1024
MAX_EDGE = 1920

def optimise_marketplace_image(content: bytes) -> tuple[bytes, int, int]:
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image must be smaller than 12 MB before upload.")
    try:
        with Image.open(BytesIO(content)) as source:
            source.verify()
        with Image.open(BytesIO(content)) as source:
            image = ImageOps.exif_transpose(source)
            if image.width < 1 or image.height < 1:
                raise ValueError("Invalid dimensions")
            image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
            has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
            image = image.convert("RGBA" if has_alpha else "RGB")
            for quality in (88, 84, 80, 76, 72, 68, 64, 60, 56, 52):
                output = BytesIO()
                image.save(output, format="WEBP", quality=quality, method=6, optimize=True)
                data = output.getvalue()
                if len(data) <= MAX_OUTPUT_BYTES:
                    return data, image.width, image.height
            # Last-resort progressive downscale; never exceed 1920px.
            while max(image.size) > 640:
                image.thumbnail((int(image.width * .85), int(image.height * .85)), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.save(output, format="WEBP", quality=50, method=6)
                data = output.getvalue()
                if len(data) <= MAX_OUTPUT_BYTES:
                    return data, image.width, image.height
            raise HTTPException(413, "Image could not be optimised below 1 MB. Please upload a smaller image.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Invalid or unsupported image file.")
