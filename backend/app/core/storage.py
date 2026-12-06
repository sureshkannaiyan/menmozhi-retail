"""Shared upload paths for Docker and direct systemd deployments.

UPLOADS_ROOT may be set explicitly. If omitted, prefer the established VPS
storage directory when present; otherwise use the Docker image default.
"""
import os
from pathlib import Path

_default_root = Path("/var/www/menmozhi-retail/uploads")
if not _default_root.exists():
    _default_root = Path("/app/uploads")

UPLOADS_ROOT = Path(os.getenv("UPLOADS_ROOT", str(_default_root))).expanduser().resolve()
PRODUCT_UPLOADS = UPLOADS_ROOT / "products"
TRYON_UPLOADS = UPLOADS_ROOT / "tryon"
TRYON_RESULTS = TRYON_UPLOADS / "results"
INVOICE_UPLOADS = UPLOADS_ROOT / "invoices"

for _path in (PRODUCT_UPLOADS, TRYON_UPLOADS, TRYON_RESULTS, INVOICE_UPLOADS):
    _path.mkdir(parents=True, exist_ok=True)
