"""Separate encrypted payment credentials for retailer sales and Menmozhi platform billing."""
import base64
import hashlib
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import BusinessSetting

DEFAULT_RAZORPAY_API_URL = "https://api.razorpay.com"


def _fernet():
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def _setting(db: Session, key: str):
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == key))
    if row is None:
        row = BusinessSetting(key=key, value={})
        db.add(row)
        db.flush()
    return row


def _api_url(value: str | None) -> str:
    url = (value or DEFAULT_RAZORPAY_API_URL).strip().rstrip("/")
    parsed = urlparse(url)
    # Razorpay credentials must never be sent to an arbitrary URL supplied by a dashboard user.
    if parsed.scheme != "https" or parsed.hostname != "api.razorpay.com" or parsed.port or parsed.username or parsed.password:
        raise HTTPException(400, "Razorpay API URL must use https://api.razorpay.com")
    return DEFAULT_RAZORPAY_API_URL


def _mode_for_key(key_id: str, mode: str | None = None) -> str:
    expected = "test" if key_id.startswith("rzp_test_") else "live" if key_id.startswith("rzp_live_") else ""
    selected = (mode or expected).strip().lower()
    if selected not in ("test", "live") or selected != expected:
        raise HTTPException(400, "Select Demo/Test for rzp_test_ keys or Live for rzp_live_ keys")
    return selected


def _store_credentials(db: Session, setting_key: str, key_id: str, key_secret: str,
                       webhook_secret: str, mode: str | None, api_base_url: str):
    key_id = key_id.strip()
    if not key_id.startswith(("rzp_test_", "rzp_live_")) or not key_secret.strip():
        raise HTTPException(400, "Provide a valid Razorpay Key ID and Key Secret")
    selected_mode = _mode_for_key(key_id, mode)
    row = _setting(db, setting_key)
    f = _fernet()
    row.value = {
        "key_id": key_id,
        "key_secret_enc": f.encrypt(key_secret.encode()).decode(),
        "webhook_secret_enc": f.encrypt(webhook_secret.encode()).decode() if webhook_secret else "",
        "mode": selected_mode,
        "api_base_url": _api_url(api_base_url),
    }
    db.commit()


def save_retailer_credentials(db: Session, key_id: str, key_secret: str,
                              webhook_secret: str = "", retailer_id: str | None = None,
                              mode: str | None = None, api_base_url: str = DEFAULT_RAZORPAY_API_URL):
    key = f"retailer_razorpay:{retailer_id}" if retailer_id else "retailer_razorpay"
    _store_credentials(db, key, key_id, key_secret, webhook_secret, mode, api_base_url)


def _decrypt_row(row, label: str):
    if not row or not row.value.get("key_id") or not row.value.get("key_secret_enc"):
        raise HTTPException(503, f"{label} Razorpay account is not configured")
    try:
        f = _fernet()
        value = row.value
        return {
            "key_id": value["key_id"],
            "key_secret": f.decrypt(value["key_secret_enc"].encode()).decode(),
            "webhook_secret": f.decrypt(value["webhook_secret_enc"].encode()).decode() if value.get("webhook_secret_enc") else "",
            "mode": value.get("mode") or ("test" if value["key_id"].startswith("rzp_test_") else "live"),
            "api_base_url": _api_url(value.get("api_base_url")),
        }
    except (InvalidToken, KeyError):
        raise HTTPException(503, f"{label} Razorpay credentials cannot be decrypted; reconfigure the account")


def retailer_credentials(db: Session, retailer_id: str | None = None):
    row = None
    if retailer_id:
        row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == f"retailer_razorpay:{retailer_id}"))
    if row is None:
        # Compatibility with existing single-retailer deployments. New retailer accounts
        # save their own credentials under a tenant-specific setting key.
        row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "retailer_razorpay"))
    return _decrypt_row(row, "Retailer")


def save_menmozhi_credentials(db: Session, key_id: str, key_secret: str,
                              webhook_secret: str = "", mode: str | None = None,
                              api_base_url: str = DEFAULT_RAZORPAY_API_URL):
    _store_credentials(db, "menmozhi_razorpay", key_id, key_secret, webhook_secret, mode, api_base_url)


def menmozhi_credentials(db: Session | None = None):
    if db is not None:
        row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "menmozhi_razorpay"))
        if row and row.value.get("key_id") and row.value.get("key_secret_enc"):
            return _decrypt_row(row, "Menmozhi platform")
    key_id = settings.MENMOZHI_RAZORPAY_KEY_ID or settings.RAZORPAY_KEY_ID
    secret = settings.MENMOZHI_RAZORPAY_KEY_SECRET or settings.RAZORPAY_KEY_SECRET
    webhook = settings.MENMOZHI_RAZORPAY_WEBHOOK_SECRET or settings.RAZORPAY_WEBHOOK_SECRET
    if not key_id or not secret:
        raise HTTPException(503, "Menmozhi platform Razorpay credentials are not configured in Super Admin Billing")
    mode = "test" if key_id.startswith("rzp_test_") else "live" if key_id.startswith("rzp_live_") else ""
    if not mode:
        raise HTTPException(503, "Menmozhi Razorpay Key ID is invalid")
    return {
        "key_id": key_id, "key_secret": secret, "webhook_secret": webhook,
        "mode": mode, "api_base_url": DEFAULT_RAZORPAY_API_URL,
    }
