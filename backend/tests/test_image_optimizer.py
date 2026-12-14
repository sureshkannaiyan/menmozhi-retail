import io
import unittest
from PIL import Image
from app.services.image_optimizer import MAX_OUTPUT_BYTES, optimise_marketplace_image
from fastapi import HTTPException

class MarketplaceImageOptimizerTests(unittest.TestCase):
    def test_large_upload_becomes_hd_webp_under_one_megabyte(self):
        source = Image.new("RGB", (3200, 2400), (120, 80, 45))
        raw = io.BytesIO()
        source.save(raw, format="JPEG", quality=95)
        optimized, width, height = optimise_marketplace_image(raw.getvalue())
        self.assertLessEqual(len(optimized), MAX_OUTPUT_BYTES)
        self.assertLessEqual(max(width, height), 1920)
        self.assertGreaterEqual(min(width, height), 1000)
        with Image.open(io.BytesIO(optimized)) as result:
            self.assertEqual(result.format, "WEBP")
            self.assertEqual(result.size, (width, height))

    def test_transparency_is_preserved(self):
        source = Image.new("RGBA", (500, 500), (255, 0, 0, 100))
        raw = io.BytesIO()
        source.save(raw, format="PNG")
        optimized, _, _ = optimise_marketplace_image(raw.getvalue())
        with Image.open(io.BytesIO(optimized)) as result:
            self.assertEqual(result.mode, "RGBA")
            self.assertLessEqual(result.getchannel("A").getextrema()[0], 100)

    def test_upload_limit_is_enforced(self):
        with self.assertRaises(HTTPException) as error:
            optimise_marketplace_image(b"x" * (12 * 1024 * 1024 + 1))
        self.assertEqual(error.exception.status_code, 413)

if __name__ == "__main__":
    unittest.main()
