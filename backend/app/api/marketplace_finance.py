import json
import re
import hmac
import hashlib
import requests
from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.database import get_db
from app.models import AuditLog, MarketplaceSellerProfile, MarketplaceListingSubscription, MarketplaceListingPricing, MarketplaceSellerLedger, MarketplaceSettlement, WebhookEvent, Tenant, User
from app.services.payment_accounts import _fernet, menmozhi_credentials
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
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


def _saved_upi(row: MarketplaceSellerProfile):
    if not row.bank_details_enc:
        return ""
    try:
        return json.loads(_fernet().decrypt(row.bank_details_enc.encode()).decode()).get("upi_id", "")
    except Exception:
        return ""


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
        "bank_account_type": row.bank_account_type,
        "upi_id": _saved_upi(row),
        "office_address": row.office_address or {},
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
        "bank_account_holder", "bank_account_number", "bank_ifsc", "bank_name", "bank_account_type", "upi_id", "office_address", "clear_bank_details"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported seller profile field.")
    row = _profile(db, tenant.id)
    legal_name = str(data.get("legal_name", row.legal_name or "") or "").strip() or None
    gst_registered = bool(data.get("gst_registered", row.gst_registered))
    gstin = str(data.get("gstin", row.gstin or "") or "").strip().upper() or None
    if gst_registered and (not gstin or not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", gstin)):
        raise HTTPException(400, "Enter a valid 15-character GSTIN for a GST-registered seller.")
    account_type = str(data.get("bank_account_type", row.bank_account_type or "") or "").strip().lower() or None
    if account_type and account_type not in ("savings", "current"):
        raise HTTPException(400, "Choose Savings or Current account type.")
    if account_type == "current" and (not gst_registered or not gstin):
        raise HTTPException(400, "GST registration and GSTIN are mandatory for a current account.")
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
    if "bank_account_type" in data:
        row.bank_account_type = account_type
    if "office_address" in data:
        office = data.get("office_address") or {}
        required_address = ("name", "building_no", "street", "village_city_town", "district", "state", "country", "pin", "mobile")
        if not isinstance(office, dict) or any(not str(office.get(key) or "").strip() for key in required_address):
            raise HTTPException(400, "Complete all required office address fields before saving.")
        row.office_address = {key: str(value).strip() for key, value in office.items() if key in (*required_address, "address_line_2")}

    bank_keys = ("bank_account_holder", "bank_account_number", "bank_ifsc", "bank_name")
    supplied = any(key in data for key in bank_keys) or "upi_id" in data
    if supplied:
        saved = {}
        if row.bank_details_enc:
            try:
                saved = json.loads(_fernet().decrypt(row.bank_details_enc.encode()).decode())
            except Exception:
                saved = {}
        holder = str(data.get("bank_account_holder") or saved.get("account_holder") or "").strip()
        account = re.sub(r"\s+", "", str(data.get("bank_account_number") or saved.get("account_number") or ""))
        ifsc = str(data.get("bank_ifsc") or saved.get("ifsc") or "").strip().upper()
        bank_name = str(data.get("bank_name") or saved.get("bank_name") or "").strip()
        upi_id = str(data.get("upi_id") if "upi_id" in data else saved.get("upi_id") or "").strip().lower()
        account_type = str(data.get("bank_account_type") or row.bank_account_type or saved.get("account_type") or "").strip().lower()
        if account_type not in ("savings", "current"):
            raise HTTPException(400, "Choose Savings or Current account type.")
        if account_type == "current" and (not gst_registered or not gstin):
            raise HTTPException(400, "GST registration and GSTIN are mandatory for a current account.")
        if not holder or not bank_name or not re.fullmatch(r"[0-9]{8,18}", account):
            raise HTTPException(400, "Enter the account holder, bank name and a valid 8–18 digit account number.")
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
            raise HTTPException(400, "Enter a valid IFSC code.")
        if upi_id and not re.fullmatch(r"[a-zA-Z0-9._-]{2,256}@[a-zA-Z][a-zA-Z0-9]{1,63}", upi_id):
            raise HTTPException(400, "Enter a valid UPI ID.")
        encrypted = _fernet().encrypt(json.dumps({
            "account_holder": holder, "account_number": account, "ifsc": ifsc, "bank_name": bank_name,
            "account_type": account_type, "upi_id": upi_id,
        }, separators=(",", ":")).encode()).decode()
        row.bank_details_enc = encrypted
        row.bank_account_last4 = account[-4:]
        row.bank_account_type = account_type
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
            "bank_details_changed": supplied or ("upi_id" in data) or bool(data.get("clear_bank_details"))},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/admin/bank-verification")
def set_manual_bank_verification(data: dict, request: Request, tenant_slug: str | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    verified = data.get("verified")
    note = str(data.get("note") or "").strip()
    if not isinstance(verified, bool):
        raise HTTPException(400, "Provide verified=true or verified=false.")
    if len(note) < 5 or len(note) > 500:
        raise HTTPException(400, "Enter a verification note (5 to 500 characters).")
    tenant = _tenant(db, user, tenant_slug)
    row = db.scalar(select(MarketplaceSellerProfile).where(
        MarketplaceSellerProfile.tenant_id == tenant.id).with_for_update())
    if not row or not row.bank_details_enc:
        raise HTTPException(409, "Seller bank details must be saved before manual verification.")
    before = {"bank_verified": bool(row.bank_verified)}
    row.bank_verified = verified
    db.add(AuditLog(
        actor_user_id=user.id,
        action="marketplace.seller_bank.manual_verification",
        resource_type="marketplace_seller_profile",
        resource_id=row.id,
        before_data=before,
        after_data={"tenant_id": tenant.id, "bank_verified": verified, "note": note[:500],
                    "verification_method": "manual"},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    return {"bank_verified": bool(row.bank_verified), "verification_method": "manual",
            "message": "Manual bank verification status updated."}


def _listing_type(value):
    kind = str(value or "services").strip().lower()
    if kind not in ("products", "services"):
        raise HTTPException(400, "listing_type must be products or services.")
    return kind


def _listing_price(db: Session, kind: str):
    row = db.get(MarketplaceListingPricing, kind)
    if not row:
        fee = Decimal("49.00") if kind == "products" else Decimal("99.00")
        gst_rate = Decimal("18.00")
    else:
        fee, gst_rate = Decimal(str(row.fee)), Decimal(str(row.gst_rate))
    gst = (fee * gst_rate / Decimal("100")).quantize(Decimal("0.01"))
    return fee, gst_rate, gst, fee + gst


def _platform_gateway(db: Session):
    return menmozhi_credentials(db)


@router.get("/subscription")
def get_listing_subscription(listing_type: str = "services", tenant_slug: str | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    kind = _listing_type(listing_type)
    fee, gst_rate, gst, total = _listing_price(db, kind)
    row = db.scalar(select(MarketplaceListingSubscription).where(
        MarketplaceListingSubscription.tenant_id == tenant.id,
        MarketplaceListingSubscription.listing_type == kind))
    exempt = bool(tenant.marketplace_subscription_exempt or (kind == "products" and tenant.products_subscription_exempt)) or user.role.code == "super_admin"
    return {"tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.display_name},
        "listing_type": kind, "billing_period": "monthly" if kind == "products" else "yearly",
        "fee": str(fee), "gst_rate": str(gst_rate), "gst_amount": str(gst), "total_amount": str(total),
        "currency": "INR", "exempt": exempt,
        "subscription": ({"id": row.id, "status": row.status, "next_charge_at": row.next_charge_at,
            "current_end_at": row.current_end_at, "activated_at": row.activated_at,
            "cancelled_at": row.cancelled_at, "auto_renew": row.status in ("active", "authenticated")} if row else None)}


@router.get("/admin/listing-pricing")
def get_listing_pricing(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    result = {}
    for kind in ("products", "services"):
        fee, rate, gst, total = _listing_price(db, kind)
        result[kind] = {"fee": str(fee), "gst_rate": str(rate), "gst_amount": str(gst), "total_amount": str(total),
            "billing_period": "monthly" if kind == "products" else "yearly"}
    return result


@router.put("/admin/listing-pricing")
def update_listing_pricing(data: dict, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    kind = _listing_type(data.get("listing_type"))
    try:
        fee = Decimal(str(data.get("fee")))
        rate = Decimal(str(data.get("gst_rate", 18)))
    except Exception:
        raise HTTPException(400, "Enter valid fee and GST rate.")
    if not fee.is_finite() or not rate.is_finite() or fee < 0 or fee > 1000000 or rate < 0 or rate > 100:
        raise HTTPException(400, "Fee or GST rate is outside the allowed range.")
    fee = fee.quantize(Decimal("0.01"))
    rate = rate.quantize(Decimal("0.01"))
    row = db.get(MarketplaceListingPricing, kind)
    if not row:
        row = MarketplaceListingPricing(listing_type=kind, fee=fee, gst_rate=rate)
        db.add(row)
    else:
        row.fee, row.gst_rate = fee, rate
    db.add(AuditLog(actor_user_id=user.id, action="marketplace.listing_pricing.update",
        resource_type="marketplace_listing_pricing", resource_id=kind,
        after_data={"listing_type": kind, "fee": str(fee), "gst_rate": str(rate)},
        ip_address=request.client.host if request.client else None))
    db.commit()
    gst = (fee * rate / Decimal("100")).quantize(Decimal("0.01"))
    return {"listing_type": kind, "fee": str(fee), "gst_rate": str(rate), "gst_amount": str(gst),
        "total_amount": str(fee + gst), "billing_period": "monthly" if kind == "products" else "yearly"}


@router.post("/subscription/start")
def start_listing_subscription(request: Request, listing_type: str = "services", tenant_slug: str | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    kind = _listing_type(listing_type)
    if user.role.code == "super_admin" or tenant.marketplace_subscription_exempt or (kind == "products" and tenant.products_subscription_exempt):
        raise HTTPException(400, "This tenant is exempt from this listing subscription payment.")
    fee, gst_rate, gst, total = _listing_price(db, kind)
    existing = db.scalar(select(MarketplaceListingSubscription).where(
        MarketplaceListingSubscription.tenant_id == tenant.id,
        MarketplaceListingSubscription.listing_type == kind).with_for_update())
    if existing and existing.status in ("created", "authenticated", "active", "pending"):
        raise HTTPException(409, "A subscription for this listing type already exists; check its current status.")
    gateway = _platform_gateway(db)
    period = "monthly" if kind == "products" else "yearly"
    label = "Monthly Product Listing" if kind == "products" else "Annual Service Listing"
    try:
        plan_resp = requests.post(f"{gateway['api_base_url']}/v1/plans",
            auth=(gateway["key_id"], gateway["key_secret"]),
            json={"period": period, "interval": 1,
                "item": {"name": f"Menmozhi Marketplace {label}", "amount": int(total * 100),
                    "currency": "INR", "description": f"{period.title()} listing ₹{fee} + GST"},
                "notes": {"tenant_id": tenant.id, "listing_type": kind}}, timeout=20)
        plan_resp.raise_for_status()
        plan = plan_resp.json()
        sub_resp = requests.post(f"{gateway['api_base_url']}/v1/subscriptions",
            auth=(gateway["key_id"], gateway["key_secret"]),
            # Cap every listing subscription at 24 months: monthly products get 24 cycles;
            # yearly services get 2 cycles.
            json={"plan_id": plan["id"], "total_count": 24 if kind == "products" else 2, "customer_notify": 1,
                "notes": {"tenant_id": tenant.id, "owner_user_id": tenant.owner_user_id, "listing_type": kind}}, timeout=20)
        sub_resp.raise_for_status()
        remote = sub_resp.json()
    except requests.RequestException:
        db.rollback()
        raise HTTPException(502, "Unable to create the listing subscription with Menmozhi Razorpay.")
    values = dict(tenant_id=tenant.id, owner_user_id=tenant.owner_user_id, listing_type=kind,
        razorpay_plan_id=plan["id"], razorpay_subscription_id=remote["id"],
        status=remote.get("status", "created"), annual_fee=fee, gst_rate=gst_rate,
        gst_amount=gst, total_amount=total, cancelled_at=None)
    if existing:
        for key, value in values.items():
            setattr(existing, key, value)
    else:
        existing = MarketplaceListingSubscription(**values)
        db.add(existing)
        db.flush()
    db.add(AuditLog(actor_user_id=user.id, action="marketplace.listing_subscription.created",
        resource_type="marketplace_listing_subscription", resource_id=existing.id,
        after_data={"tenant_id": tenant.id, "listing_type": kind, "subscription_id": remote["id"],
            "fee": str(fee), "gst_amount": str(gst), "total_amount": str(total)},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"subscription_id": remote["id"], "listing_type": kind, "status": remote.get("status", "created"),
        "checkout_url": remote.get("short_url"), "fee": str(fee), "gst_amount": str(gst),
        "total_amount": str(total), "currency": "INR", "billing_period": period,
        "message": "Complete Razorpay authorisation to enable automatic renewal."}


@router.post("/subscription/cancel")
def cancel_listing_subscription(request: Request, listing_type: str = "services", tenant_slug: str | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    kind = _listing_type(listing_type)
    row = db.scalar(select(MarketplaceListingSubscription).where(
        MarketplaceListingSubscription.tenant_id == tenant.id,
        MarketplaceListingSubscription.listing_type == kind).with_for_update())
    if not row or row.status not in ("created", "authenticated", "active", "pending"):
        raise HTTPException(409, "There is no cancellable subscription for this listing type.")
    gateway = _platform_gateway(db)
    try:
        response = requests.post(f"{gateway['api_base_url']}/v1/subscriptions/{row.razorpay_subscription_id}/cancel",
            auth=(gateway["key_id"], gateway["key_secret"]), json={"cancel_at_cycle_end": True}, timeout=20)
        response.raise_for_status()
        remote = response.json()
    except requests.RequestException:
        raise HTTPException(502, "Unable to request cancellation from Razorpay.")
    row.status = remote.get("status", row.status)
    if row.status == "cancelled":
        row.cancelled_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_user_id=user.id, action="marketplace.listing_subscription.cancel_requested",
        resource_type="marketplace_listing_subscription", resource_id=row.id,
        after_data={"tenant_id": tenant.id, "listing_type": kind, "status": row.status, "cancel_at_cycle_end": True},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"status": row.status, "listing_type": kind, "message": "Cancellation request sent to Razorpay."}


@router.post("/webhooks/razorpay")
async def marketplace_razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    try:
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(400, "Invalid Razorpay webhook payload.")
    event_type = str(payload.get("event") or "")
    if not event_type.startswith("subscription."):
        return {"received": True, "ignored": True}
    entity = ((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {}
    subscription_id = str(entity.get("id") or "")
    if not subscription_id:
        raise HTTPException(400, "Razorpay subscription ID is missing.")
    gateway = _platform_gateway(db)
    secret = gateway.get("webhook_secret") or ""
    supplied = request.headers.get("X-Razorpay-Signature") or ""
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not secret or not supplied or not hmac.compare_digest(expected, supplied):
        raise HTTPException(401, "Invalid Razorpay webhook signature.")
    event_id, digest = event_identity(raw, request.headers.get("X-Razorpay-Event-Id"))
    hook, duplicate = begin_webhook(db, "razorpay_marketplace", event_id, event_type, digest)
    if duplicate:
        return {"received": True, "duplicate": True}
    row = db.scalar(select(MarketplaceListingSubscription).where(
        MarketplaceListingSubscription.razorpay_subscription_id == subscription_id).with_for_update())
    if not row:
        finish_webhook(db, hook, "ignored")
        return {"received": True, "ignored": True}
    try:
        status = str(entity.get("status") or "").lower()
        if status:
            row.status = status
        if status == "active":
            row.activated_at = row.activated_at or datetime.now(timezone.utc)
            for key, attr in (("current_start", "current_start_at"), ("current_end", "current_end_at"), ("charge_at", "next_charge_at")):
                if entity.get(key):
                    setattr(row, attr, datetime.fromtimestamp(int(entity[key]), timezone.utc))
        if status in ("cancelled", "completed"):
            row.cancelled_at = datetime.now(timezone.utc)
        payment = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
        if payment.get("id"):
            row.last_payment_id = str(payment["id"])
        db.add(AuditLog(actor_user_id=None, action="marketplace.listing_subscription.webhook",
            resource_type="marketplace_listing_subscription", resource_id=row.id,
            after_data={"tenant_id": row.tenant_id, "event": event_type, "status": row.status}))
        db.commit()
        finish_webhook(db, hook, "processed")
        return {"received": True, "status": row.status}
    except Exception as exc:
        db.rollback()
        failed = db.get(WebhookEvent, hook.id)
        if failed:
            finish_webhook(db, failed, "failed", str(exc))
        raise


@router.get("/ledger")
def seller_ledger(tenant_slug: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    rows = db.scalars(select(MarketplaceSellerLedger).where(
        MarketplaceSellerLedger.tenant_id == tenant.id).order_by(MarketplaceSellerLedger.created_at.desc()).limit(500)).all()
    return {"items": [{"order_id": x.order_id, "gross_amount": str(x.gross_amount),
        "commission_rate": str(x.platform_commission_rate), "commission": str(x.platform_commission),
        "seller_payable": str(x.seller_payable), "status": x.status,
        "settlement_reference": x.settlement_reference, "settled_at": x.settled_at} for x in rows],
        "payable_total": str(sum((Decimal(str(x.seller_payable)) for x in rows if x.status == "payable"), Decimal("0.00")))}


@router.get("/admin/settlements")
def list_settlements(tenant_slug: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    query = select(MarketplaceSettlement).order_by(MarketplaceSettlement.created_at.desc()).limit(500)
    if tenant_slug:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
        if not tenant:
            raise HTTPException(404, "Retailer tenant not found.")
        query = query.where(MarketplaceSettlement.tenant_id == tenant.id)
    rows = db.scalars(query).all()
    return {"items": [{"id": x.id, "tenant_id": x.tenant_id, "amount": str(x.amount),
        "currency": x.currency, "reference": x.reference, "status": x.status, "created_at": x.created_at} for x in rows]}


@router.post("/admin/settlements")
def record_settlement(data: dict, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    tenant_id = str(data.get("tenant_id") or "")
    order_ids = data.get("order_ids")
    reference = str(data.get("reference") or "").strip()
    if not tenant_id or not isinstance(order_ids, list) or not order_ids or len(order_ids) > 300:
        raise HTTPException(400, "Select a retailer and payable orders.")
    if not reference or len(reference) > 120:
        raise HTTPException(400, "Enter the bank transfer reference.")
    rows = db.scalars(select(MarketplaceSellerLedger).where(
        MarketplaceSellerLedger.tenant_id == tenant_id,
        MarketplaceSellerLedger.order_id.in_(order_ids),
        MarketplaceSellerLedger.status == "payable").with_for_update()).all()
    if len(rows) != len(set(order_ids)):
        raise HTTPException(409, "One or more selected orders are not payable for this retailer.")
    amount = sum((Decimal(str(x.seller_payable)) for x in rows), Decimal("0.00"))
    if amount <= 0:
        raise HTTPException(400, "Settlement amount must be positive.")
    now = datetime.now(timezone.utc)
    settlement = MarketplaceSettlement(tenant_id=tenant_id, amount=amount, reference=reference,
        actor_user_id=user.id, status="paid")
    db.add(settlement)
    db.flush()
    for row in rows:
        row.status = "settled"
        row.settlement_reference = reference
        row.settled_at = now
    db.add(AuditLog(actor_user_id=user.id, action="marketplace.seller_settlement.recorded",
        resource_type="marketplace_settlement", resource_id=settlement.id,
        after_data={"tenant_id": tenant_id, "amount": str(amount), "order_count": len(rows), "reference": reference},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"settlement_id": settlement.id, "amount": str(amount), "currency": "INR",
        "order_count": len(rows), "reference": reference, "status": "paid"}
