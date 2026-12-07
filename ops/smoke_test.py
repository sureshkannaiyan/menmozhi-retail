import os
import sys

import requests

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
CHECKS = [
    ("/healthz", 200),
    ("/readyz", 200),
    # The public storefront must serve product and tenant branding data without login.
    ("/api/v1/storefront/config", 200),
    ("/api/v1/storefront/products?page=1&page_size=1", 200),
]

failed = []
for path, expected_status in CHECKS:
    try:
        response = requests.get(f"{BASE}{path}", timeout=8)
        passed = response.status_code == expected_status
        print(
            ("PASS" if passed else "FAIL"),
            path,
            response.status_code,
            response.text[:180],
        )
        if not passed:
            failed.append(path)
    except requests.RequestException as exc:
        print("FAIL", path, str(exc))
        failed.append(path)

sys.exit(1 if failed else 0)
