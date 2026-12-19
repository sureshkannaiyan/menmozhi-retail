import hashlib
import hmac
import uuid
from io import BytesIO
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.database import get_db
from app.models import (
    AuditLog, Tenant, TenantSetting, User, BusinessSetting, RetailerSubscriptionPlan, RetailerSubscription,
    RetailerSubscriptionInvoice, WebhookEvent,
)
from app.services.payment_accounts import menmozhi_credentials
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
from app.services.tenancy import tenant_for_user

router = APIRouter(prefix="/retailer-subscriptions", tags=["retailer-subscriptions"])
CENT = Decimal("0.01")


def _money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _tenant(db, user, slug=None):
    if user.role.code == "super_admin":
        if not slug:
            raise HTTPException(400, "Select a retailer tenant.")
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug.strip().lower(), Tenant.deleted_at.is_(None)))
        if not tenant:
            raise HTTPException(404, "Retailer tenant not found.")
        return tenant
    if user.role.code != "admin":
        raise HTTPException(403, "Retailer administrator access required.")
    return tenant_for_user(db, user)


def _plans(db):
    rows = db.scalars(select(RetailerSubscriptionPlan).order_by(RetailerSubscriptionPlan.code)).all()
    if not rows:
        rows = [
            RetailerSubscriptionPlan(code="silver", name="Silver", monthly_price=99, quarterly_price=269, half_yearly_price=499, yearly_price=899,
                                     gst_rate=18, yearly_discount_percent=0, is_active=True),
            RetailerSubscriptionPlan(code="gold", name="Gold", monthly_price=99, quarterly_price=269, half_yearly_price=499, yearly_price=899,
                                     gst_rate=18, yearly_discount_percent=0, is_active=True),
        ]
        db.add_all(rows)
        db.flush()
    return rows


def _plan_out(plan):
    return {
        "id": plan.id, "code": plan.code, "name": plan.name,
        "monthly_price": str(plan.monthly_price), "quarterly_price": str(plan.quarterly_price),
        "half_yearly_price": str(plan.half_yearly_price), "yearly_price": str(plan.yearly_price),
        "gst_rate": str(plan.gst_rate), "yearly_discount_percent": str(plan.yearly_discount_percent),
        "is_active": bool(plan.is_active),
    }


def _quote(plan, period):
    if period not in ("monthly", "quarterly", "half_yearly", "yearly"):
        raise HTTPException(400, "Choose monthly, quarterly, half_yearly or yearly billing.")
    base = _money(getattr(plan, period + "_price"))
    discount_rate = Decimal("0")
    discount = _money(base * discount_rate / Decimal("100"))
    taxable = base - discount
    gst_rate = Decimal(str(plan.gst_rate))
    gst = _money(taxable * gst_rate / Decimal("100"))
    return {"base": base, "discount": discount, "gst_rate": gst_rate,
            "gst": gst, "total": taxable + gst}


@router.get("/plans")
def list_plans(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = _plans(db)
    db.commit()
    items = [_plan_out(p) for p in rows if p.is_active]
    if user.role.code == "admin":
        tenant = tenant_for_user(db, user)
        pricing_row = db.scalar(select(TenantSetting).where(
            TenantSetting.tenant_id == tenant.id, TenantSetting.key == "retailer_subscription_pricing"))
        overrides = pricing_row.value if pricing_row and isinstance(pricing_row.value, dict) else {}
        for item in items:
            for period in ("monthly", "quarterly", "half_yearly", "yearly"):
                key = f"{item['code']}_{period}_price"
                if key in overrides:
                    item[f"{period}_price"] = overrides[key]
                    if period == "yearly":
                        item["yearly_discount_percent"] = "0"
            if "gst_rate" in overrides:
                item["gst_rate"] = overrides["gst_rate"]
    return {"items": items}


@router.get("/public-plans")
def public_subscription_plans(db: Session = Depends(get_db)):
    """Public read-only pricing for the marketplace landing page; never exposes tenant overrides or gateway credentials."""
    rows = _plans(db)
    db.commit()
    return {"items": [_plan_out(p) for p in rows if p.is_active]}


@router.get("/admin/plans")
def admin_list_plans(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    rows = _plans(db)
    db.commit()
    return {"items": [_plan_out(p) for p in rows]}


@router.put("/admin/plans/{code}")
def update_plan(code: str, data: dict, request: Request,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    code = code.strip().lower()
    if code not in ("silver", "gold"):
        raise HTTPException(404, "Plan not found.")
    allowed = {"name", "monthly_price", "quarterly_price", "half_yearly_price", "yearly_price", "gst_rate", "yearly_discount_percent", "is_active"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported plan field.")
    plan = next((p for p in _plans(db) if p.code == code), None)
    try:
        for field in ("monthly_price", "quarterly_price", "half_yearly_price", "yearly_price", "gst_rate", "yearly_discount_percent"):
            if field in data:
                value = Decimal(str(data[field]))
                if not value.is_finite() or value < 0 or value > (100 if field in ("gst_rate", "yearly_discount_percent") else 10000000):
                    raise ValueError()
                setattr(plan, field, _money(value))
        if "name" in data:
            name = str(data["name"]).strip()
            if not name or len(name) > 80:
                raise HTTPException(400, "Plan name must contain 1 to 80 characters.")
            plan.name = name
        if "is_active" in data:
            if not isinstance(data["is_active"], bool):
                raise HTTPException(400, "is_active must be boolean.")
            plan.is_active = data["is_active"]
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Enter valid non-negative prices, GST and discount values.")
    if plan.is_active and any(_money(getattr(plan, f"{period}_price")) <= 0 for period in ("monthly", "quarterly", "half_yearly", "yearly")):
        raise HTTPException(400, "Set positive prices for all four billing periods before activating this plan.")
    plan.updated_by = user.id
    db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.plan_updated",
                    resource_type="retailer_subscription_plan", resource_id=plan.id,
                    after_data={k: str(getattr(plan, k)) for k in allowed if hasattr(plan, k)},
                    ip_address=request.client.host if request.client else None))
    db.commit()
    db.refresh(plan)
    return _plan_out(plan)


@router.get("/admin/tenants/{tenant_id}/pricing")
def get_tenant_subscription_pricing(tenant_id: str, user: User = Depends(current_user),
                                    db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    tenant = db.get(Tenant, tenant_id)
    if not tenant or tenant.deleted_at:
        raise HTTPException(404, "Retailer tenant not found.")
    row = db.scalar(select(TenantSetting).where(
        TenantSetting.tenant_id == tenant.id, TenantSetting.key == "retailer_subscription_pricing"))
    return {"tenant_id": tenant.id, "overrides": row.value if row and isinstance(row.value, dict) else {}}


@router.put("/admin/tenants/{tenant_id}/pricing")
def update_tenant_subscription_pricing(tenant_id: str, data: dict, request: Request,
                                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    tenant = db.get(Tenant, tenant_id)
    if not tenant or tenant.deleted_at:
        raise HTTPException(404, "Retailer tenant not found.")
    allowed = {f"{code}_{period}_price" for code in ("silver", "gold") for period in ("monthly", "quarterly", "half_yearly", "yearly")} | {"gst_rate"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported retailer pricing field.")
    clean = {}
    try:
        for key, value in data.items():
            if value in (None, ""):
                continue
            amount = Decimal(str(value))
            maximum = Decimal("100") if key == "gst_rate" else Decimal("10000000")
            if not amount.is_finite() or amount < 0 or amount > maximum:
                raise ValueError()
            clean[key] = str(_money(amount))
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Enter valid non-negative retailer-specific prices and GST.")
    row = db.scalar(select(TenantSetting).where(
        TenantSetting.tenant_id == tenant.id, TenantSetting.key == "retailer_subscription_pricing"))
    before = row.value if row and isinstance(row.value, dict) else {}
    if row is None:
        row = TenantSetting(tenant_id=tenant.id, key="retailer_subscription_pricing", value={})
        db.add(row)
    row.value = clean
    db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.retailer_pricing_updated",
                    resource_type="tenant", resource_id=tenant.id,
                    before_data=before, after_data=clean,
                    ip_address=request.client.host if request.client else None))
    db.commit()
    return {"tenant_id": tenant.id, "overrides": clean}


@router.get("/current")
def current_subscription(tenant_slug: str | None = None,
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, tenant_slug)
    row = db.scalar(select(RetailerSubscription).where(
        RetailerSubscription.tenant_id == tenant.id
    ).order_by(RetailerSubscription.created_at.desc()))
    invoices = db.scalars(select(RetailerSubscriptionInvoice).where(
        RetailerSubscriptionInvoice.tenant_id == tenant.id
    ).order_by(RetailerSubscriptionInvoice.issued_at.desc()).limit(50)).all()
    return {
        "tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.display_name},
        "subscription": None if not row else {
            "id": row.id, "plan_code": row.plan_code, "billing_period": row.billing_period,
            "status": row.status, "base_amount": str(row.base_amount),
            "discount_amount": str(row.discount_amount), "gst_amount": str(row.gst_amount),
            "total_amount": str(row.total_amount), "activated_at": row.activated_at,
            "current_end_at": row.current_end_at, "next_charge_at": row.next_charge_at,
            "cancelled_at": row.cancelled_at,
        },
        "invoices": [{
            "id": x.id, "invoice_number": x.invoice_number, "status": x.status,
            "subtotal": str(x.subtotal), "discount_amount": str(x.discount_amount),
            "gst_amount": str(x.gst_amount), "total_amount": str(x.total_amount),
            "issued_at": x.issued_at, "paid_at": x.paid_at,
            "receipt_reference": x.receipt_reference,
        } for x in invoices],
    }


@router.post("/start")
def start_subscription(data: dict, request: Request,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    tenant = _tenant(db, user, data.get("tenant_slug"))
    # Serialize subscription creation per retailer on PostgreSQL so concurrent requests
    # cannot both pass the pending/active subscription check.
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant.id).with_for_update())
    code = str(data.get("plan_code") or "").strip().lower()
    period = str(data.get("billing_period") or "").strip().lower()
    if code not in ("silver", "gold"):
        raise HTTPException(400, "Choose Silver or Gold.")
    plan = next((p for p in _plans(db) if p.code == code and p.is_active), None)
    if not plan:
        raise HTTPException(404, "Selected subscription plan is unavailable.")
    existing = db.scalar(select(RetailerSubscription).where(
        RetailerSubscription.tenant_id == tenant.id,
        RetailerSubscription.status.in_(("created", "authenticated", "active", "pending"))
    ).order_by(RetailerSubscription.created_at.desc()).with_for_update())
    gateway = menmozhi_credentials(db)
    if existing:
        # Plan changes replace the prior Razorpay subscription. Cancel at the gateway
        # immediately before creating the replacement so two plans cannot bill together.
        if existing.razorpay_subscription_id:
            try:
                cancel_response = requests.post(
                    f"{gateway['api_base_url']}/v1/subscriptions/{existing.razorpay_subscription_id}/cancel",
                    auth=(gateway["key_id"], gateway["key_secret"]),
                    json={"cancel_at_cycle_end": 0},
                    timeout=20,
                )
                cancel_response.raise_for_status()
            except requests.RequestException:
                db.rollback()
                raise HTTPException(502, "The existing Razorpay subscription could not be cancelled. No plan change was made.")
        existing.status = "cancelled"
        existing.cancelled_at = datetime.now(timezone.utc)
        db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.replaced",
                        resource_type="retailer_subscription", resource_id=existing.id,
                        after_data={"tenant_id": tenant.id, "previous_plan": existing.plan_code,
                                    "replacement_plan": code},
                        ip_address=request.client.host if request.client else None))
        db.flush()
        # Persist the gateway cancellation before creating the replacement. If the
        # replacement creation fails, the old record must not appear billable locally.
        db.commit()
    quote = _quote(plan, period)
    pricing_row = db.scalar(select(TenantSetting).where(
        TenantSetting.tenant_id == tenant.id, TenantSetting.key == "retailer_subscription_pricing"))
    overrides = pricing_row.value if pricing_row and isinstance(pricing_row.value, dict) else {}
    price_key = f"{code}_{period}_price"
    if price_key in overrides or "gst_rate" in overrides:
        base = _money(overrides.get(price_key, quote["base"]))
        discount = quote["discount"] if price_key not in overrides else Decimal("0")
        taxable = base - discount
        gst_rate = Decimal(str(overrides.get("gst_rate", quote["gst_rate"])))
        gst = _money(taxable * gst_rate / Decimal("100"))
        quote = {"base": base, "discount": discount, "gst_rate": gst_rate,
                 "gst": gst, "total": taxable + gst}
    owner = db.get(User, tenant.owner_user_id)
    if not owner:
        raise HTTPException(409, "Retailer owner account was not found.")
    interval = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 1}[period]
    razor_period = "yearly" if period == "yearly" else "monthly"
    try:
        plan_response = requests.post(
            f"{gateway['api_base_url']}/v1/plans",
            auth=(gateway["key_id"], gateway["key_secret"]),
            json={"period": razor_period, "interval": interval,
                  "item": {"name": f"Menmozhi {plan.name} Retailer Subscription",
                           "amount": int(quote["total"] * 100), "currency": "INR",
                           "description": f"{plan.name} {period} subscription including GST"},
                  "notes": {"tenant_id": tenant.id, "plan_code": code}},
            timeout=20,
        )
        plan_response.raise_for_status()
        remote_plan = plan_response.json()
        sub_response = requests.post(
            f"{gateway['api_base_url']}/v1/subscriptions",
            auth=(gateway["key_id"], gateway["key_secret"]),
            json={"plan_id": remote_plan["id"], "total_count": {"monthly": 120, "quarterly": 40, "half_yearly": 20, "yearly": 10}[period],
                  "customer_notify": 1,
                  "notes": {"tenant_id": tenant.id, "owner_user_id": owner.id,
                            "plan_code": code, "billing_period": period}},
            timeout=20,
        )
        sub_response.raise_for_status()
        remote = sub_response.json()
    except requests.RequestException:
        db.rollback()
        raise HTTPException(502, "Unable to create the subscription using Menmozhi platform Razorpay.")
    row = RetailerSubscription(
        tenant_id=tenant.id, plan_id=plan.id, plan_code=code, billing_period=period,
        base_amount=quote["base"], discount_amount=quote["discount"], gst_rate=quote["gst_rate"],
        gst_amount=quote["gst"], total_amount=quote["total"], razorpay_plan_id=remote_plan["id"],
        razorpay_subscription_id=remote["id"], status=remote.get("status", "created"),
    )
    db.add(row)
    db.flush()
    db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.created",
                    resource_type="retailer_subscription", resource_id=row.id,
                    after_data={"tenant_id": tenant.id, "plan_code": code, "billing_period": period,
                                "amount": str(quote["total"])},
                    ip_address=request.client.host if request.client else None))
    db.commit()
    return {"subscription_id": remote["id"], "status": row.status,
            "checkout_url": remote.get("short_url"), "plan_code": code,
            "billing_period": period, "base_amount": str(quote["base"]),
            "discount_amount": str(quote["discount"]), "gst_amount": str(quote["gst"]),
            "total_amount": str(quote["total"]), "currency": "INR"}


def _cancel_subscription_gateway(row, gateway):
    if not row.razorpay_subscription_id:
        return
    response = requests.post(
        f"{gateway['api_base_url']}/v1/subscriptions/{row.razorpay_subscription_id}/cancel",
        auth=(gateway["key_id"], gateway["key_secret"]),
        json={"cancel_at_cycle_end": 0},
        timeout=20,
    )
    response.raise_for_status()


@router.get("/admin/subscriptions")
def admin_subscriptions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")

    # Return every active retailer tenant, including retailers who have never
    # subscribed or whose previous subscription has ended.
    tenants = db.scalars(
        select(Tenant).where(Tenant.deleted_at.is_(None)).order_by(Tenant.display_name)
    ).all()
    rows = db.execute(
        select(RetailerSubscription, Tenant)
        .join(Tenant, Tenant.id == RetailerSubscription.tenant_id)
        .where(Tenant.deleted_at.is_(None))
        .order_by(RetailerSubscription.created_at.desc())
    ).all()
    latest = {}
    for row, tenant in rows:
        latest.setdefault(tenant.id, row)

    now = datetime.now(timezone.utc)
    items = []
    for tenant in tenants:
        row = latest.get(tenant.id)
        status = str(row.status or "").lower() if row else "not_subscribed"
        end_at = (row.current_end_at or row.next_charge_at) if row else None
        subscribed = bool(row and status == "active" and (not end_at or end_at.replace(tzinfo=end_at.tzinfo or timezone.utc) > now))
        items.append({
            "id": row.id if row else None,
            "tenant_id": tenant.id,
            "tenant_name": tenant.display_name,
            "tenant_slug": tenant.slug,
            "subscription_status": "active" if subscribed else ("not_subscribed" if not row or status in ("cancelled", "completed", "expired", "halted") else status),
            "status": status,
            "is_subscribed": subscribed,
            "plan_code": row.plan_code if row else None,
            "billing_period": row.billing_period if row else None,
            "base_amount": str(row.base_amount) if row else None,
            "discount_amount": str(row.discount_amount) if row else None,
            "gst_amount": str(row.gst_amount) if row else None,
            "total_amount": str(row.total_amount) if row else None,
            "subscription_date": row.activated_at or row.created_at if row else None,
            "created_at": row.created_at if row else None,
            "renewal_date": end_at if row else None,
            "next_charge_at": row.next_charge_at if row else None,
            "cancelled_at": row.cancelled_at if row else None,
        })
    return {"items": items, "total": len(items)}


@router.post("/admin/subscriptions/{subscription_id}/cancel")
def admin_cancel_subscription(subscription_id: str, request: Request,
                              user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    row = db.scalar(select(RetailerSubscription).where(
        RetailerSubscription.id == subscription_id
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Subscription not found.")
    if row.status not in ("created", "authenticated", "active", "pending"):
        raise HTTPException(409, "This subscription is already closed.")
    gateway = menmozhi_credentials(db)
    try:
        _cancel_subscription_gateway(row, gateway)
    except requests.RequestException:
        db.rollback()
        raise HTTPException(502, "Razorpay could not cancel this subscription. The local record was not changed.")
    row.status = "cancelled"
    row.cancelled_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.admin_cancelled",
                    resource_type="retailer_subscription", resource_id=row.id,
                    after_data={"tenant_id": row.tenant_id, "plan_code": row.plan_code},
                    ip_address=request.client.host if request.client else None))
    db.commit()
    return {"cancelled": True, "subscription_id": row.id, "status": row.status}


@router.post("/admin/subscriptions/cancel-all")
def admin_cancel_all_subscriptions(request: Request,
                                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    rows = db.scalars(select(RetailerSubscription).where(
        RetailerSubscription.status.in_(("created", "authenticated", "active", "pending"))
    ).order_by(RetailerSubscription.created_at.desc()).with_for_update()).all()
    gateway = menmozhi_credentials(db)
    cancelled, failed = [], []
    for row in rows:
        try:
            _cancel_subscription_gateway(row, gateway)
            row.status = "cancelled"
            row.cancelled_at = datetime.now(timezone.utc)
            db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.admin_cancelled_all",
                            resource_type="retailer_subscription", resource_id=row.id,
                            after_data={"tenant_id": row.tenant_id, "plan_code": row.plan_code},
                            ip_address=request.client.host if request.client else None))
            cancelled.append(row.id)
        except requests.RequestException:
            failed.append(row.id)
    db.commit()
    return {"cancelled_count": len(cancelled), "failed_count": len(failed),
            "cancelled_subscription_ids": cancelled, "failed_subscription_ids": failed}


@router.get("/admin/unpaid")
def unpaid_retailers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    rows = db.execute(
        select(RetailerSubscriptionInvoice, Tenant)
        .join(Tenant, Tenant.id == RetailerSubscriptionInvoice.tenant_id)
        .where(RetailerSubscriptionInvoice.status.in_(("unpaid", "failed", "overdue")))
        .order_by(RetailerSubscriptionInvoice.due_at.asc().nullsfirst())
        .limit(1000)
    ).all()
    return {"items": [{
        "invoice_id": invoice.id, "invoice_number": invoice.invoice_number,
        "tenant_id": tenant.id, "tenant_name": tenant.display_name, "tenant_slug": tenant.slug,
        "status": invoice.status, "amount": str(invoice.total_amount),
        "due_at": invoice.due_at, "issued_at": invoice.issued_at,
    } for invoice, tenant in rows]}


@router.get("/admin/billing-profile")
def get_billing_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "menmozhi_billing_profile"))
    value = row.value if row and isinstance(row.value, dict) else {}
    return {"legal_name": value.get("legal_name", "Menmozhi Technologies Pvt Ltd"),
            "gstin": value.get("gstin", ""), "address": value.get("address", "")}


@router.put("/admin/billing-profile")
def update_billing_profile(data: dict, request: Request,
                           user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code != "super_admin":
        raise HTTPException(403, "Super Admin access required.")
    allowed = {"legal_name", "gstin", "address"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported billing profile field.")
    legal_name = str(data.get("legal_name") or "").strip()
    gstin = str(data.get("gstin") or "").strip().upper()
    address = str(data.get("address") or "").strip()
    if not legal_name or len(legal_name) > 160 or not address or len(address) > 500:
        raise HTTPException(400, "Enter the legal business name and registered address.")
    if gstin and (len(gstin) != 15 or not gstin[:2].isdigit()):
        raise HTTPException(400, "Enter a valid 15-character GSTIN.")
    row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "menmozhi_billing_profile"))
    if row is None:
        row = BusinessSetting(key="menmozhi_billing_profile", value={})
        db.add(row)
    row.value = {"legal_name": legal_name, "gstin": gstin, "address": address}
    db.add(AuditLog(actor_user_id=user.id, action="retailer_subscription.billing_profile_updated",
                    resource_type="business_setting", resource_id=row.key,
                    after_data={"legal_name": legal_name, "gstin_configured": bool(gstin)},
                    ip_address=request.client.host if request.client else None))
    db.commit()
    return {"legal_name": legal_name, "gstin": gstin, "address": address}


@router.get("/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: str, tenant_slug: str | None = None,
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Download a retailer-scoped subscription tax invoice / payment receipt."""
    tenant = _tenant(db, user, tenant_slug)
    invoice = db.scalar(select(RetailerSubscriptionInvoice).where(
        RetailerSubscriptionInvoice.id == invoice_id,
        RetailerSubscriptionInvoice.tenant_id == tenant.id,
    ))
    if not invoice:
        raise HTTPException(404, "Subscription invoice not found.")

    # Seller tax identifiers are intentionally not fabricated. Configure the
    # Menmozhi legal name/address/GSTIN in platform billing before issuing tax invoices.
    settings_row = db.scalar(select(BusinessSetting).where(BusinessSetting.key == "menmozhi_billing_profile"))
    profile = settings_row.value if settings_row and isinstance(settings_row.value, dict) else {}
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 52
    pdf.setTitle(f"Menmozhi subscription invoice {invoice.invoice_number}")
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(48, y, "MENMOZHI TECHNOLOGIES PVT LTD")
    y -= 23
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(48, y, "SUBSCRIPTION TAX INVOICE / PAYMENT RECEIPT")
    y -= 25
    pdf.setFont("Helvetica", 9)
    for line in [
        str(profile.get("legal_name") or "Menmozhi Technologies Pvt Ltd"),
        str(profile.get("address") or "Registered business address not configured"),
        "GSTIN: " + str(profile.get("gstin") or "Not configured"),
        "Invoice number: " + invoice.invoice_number,
        "Invoice date: " + (invoice.issued_at.strftime("%d-%m-%Y") if invoice.issued_at else "—"),
        "Retailer: " + str(tenant.display_name or tenant.slug),
        "Retailer ID: " + str(tenant.slug),
        "Billing period: " + str(invoice.billing_period),
        "Payment status: " + str(invoice.status).upper(),
    ]:
        pdf.drawString(48, y, line[:110])
        y -= 15
    y -= 10
    pdf.line(48, y, width - 48, y)
    y -= 24
    rows = [
        ("Subscription amount", invoice.subtotal),
        ("Discount", -invoice.discount_amount),
        (f"GST ({invoice.gst_rate}%)", invoice.gst_amount),
        ("Total payable (INR)", invoice.total_amount),
    ]
    for label, amount in rows:
        pdf.setFont("Helvetica-Bold" if label.startswith("Total") else "Helvetica", 10)
        pdf.drawString(48, y, label)
        pdf.drawRightString(width - 48, y, f"INR {Decimal(str(amount)):,.2f}")
        y -= 20
    y -= 12
    pdf.setFont("Helvetica", 9)
    pdf.drawString(48, y, "Razorpay payment reference: " + str(invoice.razorpay_payment_id or "Not paid"))
    y -= 15
    pdf.drawString(48, y, "Receipt reference: " + str(invoice.receipt_reference or "—"))
    y -= 30
    pdf.setFont("Helvetica-Oblique", 8)
    pdf.drawString(48, y, "This document reflects the subscription and payment records maintained by Menmozhi.")
    if not profile.get("gstin"):
        y -= 13
        pdf.drawString(48, y, "Seller GSTIN is not configured. Configure the platform billing profile before treating this as a GST tax invoice.")
    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    filename = f"{invoice.invoice_number}.pdf"
    return StreamingResponse(buffer, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/webhook/razorpay")
async def retailer_subscription_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    signature = request.headers.get("X-Razorpay-Signature") or ""
    try:
        import json
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(400, "Invalid Razorpay webhook payload.")
    gateway = menmozhi_credentials(db)
    secret = gateway.get("webhook_secret") or ""
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not secret or not signature or not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Invalid Razorpay webhook signature.")
    event_type = str(payload.get("event") or "")
    sub_entity = ((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {}
    payment_entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
    subscription_id = str(sub_entity.get("id") or payment_entity.get("subscription_id") or "")
    if not subscription_id:
        return {"received": True, "ignored": True}
    event_id, digest = event_identity(raw, request.headers.get("X-Razorpay-Event-Id"))
    hook, duplicate = begin_webhook(db, "razorpay_retailer_subscription", event_id, event_type, digest)
    if duplicate:
        return {"received": True, "duplicate": True}
    row = db.scalar(select(RetailerSubscription).where(
        RetailerSubscription.razorpay_subscription_id == subscription_id).with_for_update())
    if not row:
        finish_webhook(db, hook, "ignored")
        return {"received": True, "ignored": True}
    status = str(sub_entity.get("status") or "").lower()
    if status:
        row.status = status
    elif event_type == "payment.failed" and str(payment_entity.get("subscription_id") or "") == subscription_id:
        row.status = "halted"
    if status == "active":
        row.activated_at = row.activated_at or datetime.now(timezone.utc)
        for key, attr in (("current_start", "current_start_at"), ("current_end", "current_end_at"), ("charge_at", "next_charge_at")):
            if sub_entity.get(key):
                setattr(row, attr, datetime.fromtimestamp(int(sub_entity[key]), timezone.utc))
    if status in ("cancelled", "completed"):
        row.cancelled_at = datetime.now(timezone.utc)
    payment = payment_entity
    payment_id = str(payment.get("id") or "")
    if payment_id:
        row.last_payment_id = payment_id
    if event_type == "subscription.charged" and payment_id:
        existing_invoice = db.scalar(select(RetailerSubscriptionInvoice).where(
            RetailerSubscriptionInvoice.razorpay_payment_id == payment_id))
        if not existing_invoice:
            issued = datetime.now(timezone.utc)
            invoice_no = "MMR-" + issued.strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:8].upper()
            db.add(RetailerSubscriptionInvoice(
                subscription_id=row.id, tenant_id=row.tenant_id, invoice_number=invoice_no,
                billing_period=row.billing_period, subtotal=row.base_amount,
                discount_amount=row.discount_amount, gst_rate=row.gst_rate,
                gst_amount=row.gst_amount, total_amount=row.total_amount, status="paid",
                razorpay_payment_id=payment_id, issued_at=issued, paid_at=issued,
                receipt_reference=payment_id,
            ))
    if event_type in ("subscription.halted", "payment.failed"):
        # Keep failed payment visible for Super Admin follow-up; do not silently extend access.
        failed_payment_id = payment_id or None
        duplicate_failure = db.scalar(select(RetailerSubscriptionInvoice).where(
            RetailerSubscriptionInvoice.razorpay_payment_id == failed_payment_id
        )) if failed_payment_id else None
        if not duplicate_failure:
            issued = datetime.now(timezone.utc)
            db.add(RetailerSubscriptionInvoice(
                subscription_id=row.id, tenant_id=row.tenant_id,
                invoice_number="MMR-" + issued.strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:8].upper(),
                billing_period=row.billing_period, subtotal=row.base_amount,
                discount_amount=row.discount_amount, gst_rate=row.gst_rate,
                gst_amount=row.gst_amount, total_amount=row.total_amount, status="failed",
                razorpay_payment_id=failed_payment_id, issued_at=issued,
                notes="Razorpay reported a failed or halted subscription payment.",
            ))
    db.add(AuditLog(actor_user_id=None, action="retailer_subscription.webhook",
                    resource_type="retailer_subscription", resource_id=row.id,
                    after_data={"event": event_type, "status": row.status, "payment_id": payment_id or None}))
    db.commit()
    finish_webhook(db, hook, "processed")
    return {"received": True, "status": row.status}
