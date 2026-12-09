import asyncio
import io
import os
import tempfile
from unittest.mock import Mock
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

# Importing the catalogue router creates the configured upload directories.
# Give CI a writable temporary root before that import; production remains unchanged.
_TEST_UPLOADS_ROOT = tempfile.TemporaryDirectory(prefix="menmozhi-product-media-tests-")
os.environ["UPLOADS_ROOT"] = _TEST_UPLOADS_ROOT.name

from app.api import catalog
from PIL import Image


class ProductMediaRouteTests(unittest.TestCase):
    def test_product_media_access_is_shared_across_retailer_accounts(self):
        product = SimpleNamespace(retailer_id="retailer-a", status="approved", is_published=True)
        user = SimpleNamespace(
            role=SimpleNamespace(code="end_user"),
            retailer_id="retailer-b",
            parent_user_id="retailer-b",
        )

        # In this dedicated single-showroom deployment, route permissions—not
        # product ownership metadata—govern product/media management access.
        catalog.require_product_owner(product, user)

    def test_uploaded_product_image_is_served_inline_with_cache_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / "new-product-photo.jpg"
            image.write_bytes(b"test image bytes")
            with patch.object(catalog, "PRODUCT_UPLOADS", root):
                response = catalog.serve_product_image("new-product-photo.jpg")

        self.assertEqual(Path(response.path), image)
        self.assertEqual(response.headers.get("cache-control"), "public, max-age=31536000, immutable")
        self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        self.assertTrue(response.headers.get("content-disposition", "").startswith("inline;"))

    def test_new_upload_returns_the_established_static_image_url(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            buffer = io.BytesIO()
            Image.new("RGB", (3, 3), color=(20, 90, 180)).save(buffer, format="JPEG")
            payload = buffer.getvalue()

            class FakeUpload:
                content_type = "image/jpeg"

                async def read(self):
                    return payload

            with patch.object(catalog, "PRODUCT_UPLOADS", root), patch.object(catalog, "require_product_media"):
                result = asyncio.run(catalog.upload_product_image(FakeUpload(), object(), Mock()))

            self.assertTrue(result["image_url"].startswith("/uploads/products/"))
            self.assertTrue((root / result["filename"]).is_file())
            self.assertEqual(result["image_url"], f"/uploads/products/{result['filename']}")

    def test_unknown_product_image_returns_not_found(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(catalog, "PRODUCT_UPLOADS", Path(folder)):
                with self.assertRaises(HTTPException) as raised:
                    catalog.serve_product_image("missing-photo.png")

        self.assertEqual(raised.exception.status_code, 404)

    def test_path_traversal_filename_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(catalog, "PRODUCT_UPLOADS", Path(folder)):
                with self.assertRaises(HTTPException) as raised:
                    catalog.serve_product_image("../secret.jpg")

        self.assertEqual(raised.exception.status_code, 404)

    def test_unsupported_image_extension_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(catalog, "PRODUCT_UPLOADS", Path(folder)):
                with self.assertRaises(HTTPException) as raised:
                    catalog.serve_product_image("document.pdf")

        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
