"""Retailer-owned payment gateway settings.

Retailer credentials are stored per tenant. Staff can manage only the
Razorpay account belonging to their assigned retailer.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, has_permission
from app.core.database import get_db
from app.models import AuditLog, BusinessSetting, User
from app.services.payment_accounts import (
    DEFAULT_RAZORPAY_API_URL,
    save_retailer_credentials,
)

router = APIRouter(prefix="/billing", tags=["billing"])


def _retailer_tenant_id(db: Session, user: User) -> str:
    role_code = getattr(getattr(user, "role", None), "code", None)
    if role_code == "admin":
        tenant_id = getattr(user, "retailer_id", None) or user.id
    elif role_code == "end_user":
        if not has_permission(db, user, "billing.configure"):
            raise HTTPException(403, "Missing permission: billing.configure")
        tenant_id = getattr(user, "retailer_id", None) or getattr(user, "parent_user_id", None)
    else:
        raise HTTPException(403, "Retailer or authorised staff account required")

    if not tenant_id:
        raise HTTPException(403, "This staff account is not assigned to a retailer")
    return str(tenant_id)


def _public_gateway_status(row: BusinessSetting | None) -> dict:
    value = row.value if row and isinstance(row.value, dict) else {}
    key_id = str(value.get("key_id") or "")
    secret_configured = bool(value.get("key_secret_enc"))
    webhook_configured = bool(value.get("webhook_secret_enc"))
    mode = value.get("mode") or (
        "test" if key_id.startswith("rzp_test_") else "live" if key_id.startswith("rzp_live_") else ""
    )
    return {
        "configured": bool(key_id and secret_configured),
        "key_id": key_id,
        "mode": mode,
        "secret_configured": secret_configured,
        "webhook_configured": webhook_configured,
        "api_base_url": value.get("api_base_url") or DEFAULT_RAZORPAY_API_URL,
    }


def _retailer_gateway_row(db: Session, tenant_id: str):
    # Never read the legacy unscoped retailer_razorpay row for a tenant.
    return db.scalar(
        select(BusinessSetting).where(
            BusinessSetting.key == f"retailer_razorpay:{tenant_id}"
        )
    )


@router.get("/razorpay/config")
def get_retailer_razorpay_config(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tenant_id = _retailer_tenant_id(db, user)
    return _public_gateway_status(_retailer_gateway_row(db, tenant_id))


@router.put("/razorpay/config")
def put_retailer_razorpay_config(
    data: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tenant_id = _retailer_tenant_id(db, user)
    key_id = str(data.get("key_id") or "").strip()
    key_secret = str(data.get("key_secret") or "")
    webhook_secret = str(data.get("webhook_secret") or "")
    mode = str(data.get("mode") or "").strip().lower()
    api_base_url = str(data.get("api_base_url") or DEFAULT_RAZORPAY_API_URL).strip()

    if not key_id or not key_secret.strip() or not webhook_secret.strip():
        raise HTTPException(400, "Enter the Razorpay Key ID, Key Secret and Webhook Secret")
    if len(key_id) > 100 or len(key_secret) > 512 or len(webhook_secret) > 512:
        raise HTTPException(400, "Razorpay credential fields exceed the allowed length")

    try:
        # The audit record contains identifiers and mode only, never credential material.
        db.add(AuditLog(
            actor_user_id=user.id,
            action="retailer_razorpay_configured",
            resource_type="retailer_razorpay",
            resource_id=tenant_id,
            after_data={
                "key_id": key_id,
                "mode": mode,
                "webhook_configured": True,
            },
        ))
        save_retailer_credentials(
            db,
            key_id=key_id,
            key_secret=key_secret,
            webhook_secret=webhook_secret,
            retailer_id=tenant_id,
            mode=mode,
            api_base_url=api_base_url,
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(500, "Unable to save retailer Razorpay configuration")

    return _public_gateway_status(_retailer_gateway_row(db, tenant_id))
