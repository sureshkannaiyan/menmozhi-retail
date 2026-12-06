"""Shared upload paths for Docker and direct systemd deployments.

UPLOADS_ROOT may be set explicitly. If omitted, prefer the established VPS
storage directory when present; otherwise use the Docker image default.
"""
import os
from pathlib import Path

_legacy_vps_root = Path("/var/www/menmozhi-retail/uploads")
_legacy_app_root = Path("/app/uploads")
if _legacy_vps_root.exists():
    _default_root = _legacy_vps_root
elif _legacy_app_root.exists():
    # Preserve existing uploads from earlier deployments.
    _default_root = _legacy_app_root
else:
    # For a systemd/host deployment, keep uploads beside the checked-out project.
    _project_root = Path(__file__).resolve().parents[3]
    _default_root = Path("/app/uploads") if _project_root == Path("/") else _project_root / "uploads"

UPLOADS_ROOT = Path(os.getenv("UPLOADS_ROOT", str(_default_root))).expanduser().resolve()
PRODUCT_UPLOADS = UPLOADS_ROOT / "products"
TRYON_UPLOADS = UPLOADS_ROOT / "tryon"
TRYON_RESULTS = TRYON_UPLOADS / "results"
INVOICE_UPLOADS = UPLOADS_ROOT / "invoices"

for _path in (PRODUCT_UPLOADS, TRYON_UPLOADS, TRYON_RESULTS, INVOICE_UPLOADS):
    _path.mkdir(parents=True, exist_ok=True)
