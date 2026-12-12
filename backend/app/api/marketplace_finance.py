import json
import re
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.database import get_db
from app.models import AuditLog, MarketplaceSellerProfile, Tenant, User
from app.services.payment_accounts import _fernet
from app.services.tenancy import tenant_for_user

router = APIRouter(prefix="/marketplace/seller-profile", tags=["marketplace-finance"])


def _tenant(db: Session, user: User, tenant_slug: str | None):
    if user.role.code == "super_admin":
        if not tenant_slug:
            raise HTTPException(400, "Select a retailer tenant.")
        row = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug.strip().lower(), Tenant.deleted_at.is_(None)))
        if not row:
            raise HTTPException(404, "Retailer tenant not found.")
        return row
    if user.role.code != "admin":
        raise HTTPException(403, "Only the retailer owner can manage tax and payout details.")
    return tenant_for_user(db, user)


def _profile(db: Session, tenant_id: str):
    row = db.scalar(select(MarketplaceSellerProfile).where(MarketplaceSellerProfile.tenant_id == tenant_id))
    if not row:
        row = MarketplaceSellerProfile(tenant_id=tenant_id)
        db.add(row)
        db.flush()
    return row


def _out(row: MarketplaceSellerProfile):
    return {
        "legal_name": row.legal_name,
        "gst_registered": bool(row.gst_registered),
        "gstin": row.gstin,
        "state": row.state,
        "country": row.country or "India",
        "bank_account_masked": ("••••" + row.bank_account_last4) if row.bank_account_last4 else None,
        "bank_details_configured": bool(row.bank_details_enc),
        "bank_verified": bool(row.bank_verified),
    }


@router.get("")
def get_seller_profile(tenant_slug: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    row = _profile(db, tenant.id)
    db.commit()
    return _out(row)


@router.put("")
def update_seller_profile(data: dict, request: Request, tenant_slug: str | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    allowed = {"legal_name", "gst_registered", "gstin", "state", "country",
        "bank_account_holder", "bank_account_number", "bank_ifsc", "bank_name", "clear_bank_details"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported seller profile field.")
    row = _profile(db, tenant.id)
    legal_name = str(data.get("legal_name", row.legal_name or "") or "").strip() or None
    gst_registered = bool(data.get("gst_registered", row.gst_registered))
    gstin = str(data.get("gstin", row.gstin or "") or "").strip().upper() or None
    if gst_registered and (not gstin or not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", gstin)):
        raise HTTPException(400, "Enter a valid 15-character GSTIN for a GST-registered seller.")
    if not gst_registered:
        gstin = None
    state = str(data.get("state", row.state or "") or "").strip() or None
    country = str(data.get("country", row.country or "India") or "India").strip()
    if not country:
        raise HTTPException(400, "Country is required.")
    row.legal_name = legal_name
    row.gst_registered = gst_registered
    row.gstin = gstin
    row.state = state
    row.country = country

    bank_keys = ("bank_account_holder", "bank_account_number", "bank_ifsc", "bank_name")
    supplied = any(key in data for key in bank_keys)
    if supplied:
        holder = str(data.get("bank_account_holder") or "").strip()
        account = re.sub(r"\s+", "", str(data.get("bank_account_number") or ""))
        ifsc = str(data.get("bank_ifsc") or "").strip().upper()
        bank_name = str(data.get("bank_name") or "").strip()
        if not holder or not bank_name or not re.fullmatch(r"[0-9]{8,18}", account):
            raise HTTPException(400, "Enter the account holder, bank name and a valid 8–18 digit account number.")
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
            raise HTTPException(400, "Enter a valid IFSC code.")
        encrypted = _fernet().encrypt(json.dumps({
            "account_holder": holder, "account_number": account, "ifsc": ifsc, "bank_name": bank_name,
        }, separators=(",", ":")).encode()).decode()
        row.bank_details_enc = encrypted
        row.bank_account_last4 = account[-4:]
        row.bank_verified = False
    if data.get("clear_bank_details"):
        row.bank_details_enc = None
        row.bank_account_last4 = None
        row.bank_verified = False

    db.add(AuditLog(
        actor_user_id=user.id, action="marketplace.seller_profile.update",
        resource_type="marketplace_seller_profile", resource_id=row.id,
        after_data={"tenant_id": tenant.id, "gst_registered": row.gst_registered,
            "gstin_present": bool(row.gstin), "bank_details_configured": bool(row.bank_details_enc),
            "bank_details_changed": supplied or bool(data.get("clear_bank_details"))},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    db.refresh(row)
    return _out(row)
