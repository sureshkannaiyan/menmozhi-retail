import unittest
from io import BytesIO
from types import SimpleNamespace

from PIL import Image

from app.services.tryon_prompts import add_brand_watermark, build_tryon_prompt


class TryOnPromptTests(unittest.TestCase):
    def test_catalogue_prompt_assigns_image_roles_and_requires_visible_edit(self):
        product = SimpleNamespace(
            name="Kanchipuram Silk Saree",
            brand="Menmozhi Demo",
            description="Maroon silk saree with gold zari border",
        )
        prompt = build_tryon_prompt("front", product=product)
        self.assertIn("IMAGE 1 is the customer's original photograph", prompt)
        self.assertIn("IMAGE 2 is the exact selected catalogue product reference", prompt)
        self.assertIn("NEVER return IMAGE 1 unchanged", prompt)
        self.assertIn("Kanchipuram Silk Saree", prompt)
        self.assertIn("gold zari border", prompt)

    def test_physical_garment_prompt_ignores_hands_and_background(self):
        prompt = build_tryon_prompt("left", is_physical_garment=True)
        self.assertIn("physical-garment reference photograph", prompt)
        self.assertIn("ignore hands, people, hangers", prompt)
        self.assertIn("LEFT SIDE", prompt)

    def test_in_frame_physical_garment_prompt_uses_single_customer_image(self):
        prompt = build_tryon_prompt(
            "front",
            is_physical_garment=True,
            physical_garment_in_same_image=True,
        )
        self.assertIn("customer and the physical garment/accessory", prompt)
        self.assertIn("do not expect a second image", prompt)
        self.assertIn("held item into a naturally worn item", prompt)
        self.assertNotIn("IMAGE 2 is the selected item reference", prompt)

    def test_watermark_preserves_dimensions_and_adds_brand(self):
        original = BytesIO()
        Image.new("RGB", (600, 800), (120, 80, 40)).save(original, format="PNG")
        result = Image.open(BytesIO(add_brand_watermark(original.getvalue()))).convert("RGB")
        self.assertEqual(result.size, (600, 800))
        # The bottom band must differ from an unmodified original image.
        self.assertNotEqual(result.getpixel((300, 760)), (120, 80, 40))


    def test_generated_preview_uses_clean_studio_background_instead_of_original_room(self):
        prompt = build_tryon_prompt("front")
        self.assertIn("Remove or replace the original room/background", prompt)
        self.assertIn("powder-blue fading into warm ivory", prompt)
        self.assertIn("do not retain shelves, curtains", prompt)

if __name__ == "__main__":
    unittest.main()
