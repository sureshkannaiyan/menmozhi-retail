"""Persistent shared uploads storage.

The production/non-Docker deployment guide and the original application use
/app/uploads. Keep that location as the default so existing product photos,
customer captures and generated previews remain available across releases.
Set UPLOADS_ROOT explicitly only when the shared storage volume is mounted
at a different path.
"""
import os
from pathlib import Path

UPLOADS_ROOT = Path(os.getenv("UPLOADS_ROOT", "/app/uploads")).expanduser().resolve()
PRODUCT_UPLOADS = UPLOADS_ROOT / "products"
TRYON_UPLOADS = UPLOADS_ROOT / "tryon"
TRYON_RESULTS = TRYON_UPLOADS / "results"
INVOICE_UPLOADS = UPLOADS_ROOT / "invoices"

for _path in (PRODUCT_UPLOADS, TRYON_UPLOADS, TRYON_RESULTS, INVOICE_UPLOADS):
    _path.mkdir(parents=True, exist_ok=True)
