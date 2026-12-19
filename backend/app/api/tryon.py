from datetime import datetime, timezone, date, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from decimal import Decimal
import uuid, hashlib, secrets, hmac, requests
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select, func, and_, or_
from sqlalchemy.orm import Session
from redis import Redis
from rq import Queue
from PIL import Image, UnidentifiedImageError
from app.core.database import get_db
from app.core.config import settings
from app.models import User, Role, Tenant, Category, TryOnGuestSession, TryOnCreditPurchase, Product, ProductVariant, TryOnJob, TryOnQuotaSetting, TryOnDailyUsage, ClientServiceWallet, ClientCreditTransaction, UserPrivacyConsent, AICreditWallet, AICreditTransaction, BusinessSetting, CommerceActivityEvent
from app.api.deps import current_user, allow_roles, has_permission, bearer
from app.core.security import decode_token, hash_password
from app.services.payment_accounts import menmozhi_credentials
from app.services.tryon_billing import tryon_credit_quote, verify_captured_payment, apply_captured_image_credits, calculate_purchased_reservation, parse_image_counts
from app.services.guest_sessions import guest_token_digest, new_guest_token
from app.services.tenancy import tenant_for_user, resolve_public_tenant, tenant_setting
from app.services.vto_eligibility import vto_category_allowed
from app.core.storage import TRYON_UPLOADS, TRYON_RESULTS
from app.services.realtime import redis_event_stream
from app.services.webhook_events import event_identity, begin_webhook, finish_webhook
router=APIRouter(prefix="/tryon",tags=["virtual-try-on"])
UPLOAD=TRYON_UPLOADS
UPLOAD.mkdir(parents=True,exist_ok=True)
ALLOWED={"image/jpeg":"jpg","image/png":"png","image/webp":"webp"}

def effective_product_tenant_id(db, product):
    """Resolve tenant ownership consistently with the public storefront scope.

    Legacy catalogue rows may be associated with a retailer through either
    retailer_id or created_by while tenant_id is still NULL. The storefront
    deliberately exposes both forms, so Try-On must resolve both as well.
    """
    if not product:
        return None
    if product.tenant_id:
        return product.tenant_id
    owner_ids = []
    for owner_id in (getattr(product, "retailer_id", None), getattr(product, "created_by", None)):
        if owner_id and owner_id not in owner_ids:
            owner_ids.append(owner_id)
    for owner_id in owner_ids:
        tenant_id = db.scalar(select(Tenant.id).where(Tenant.owner_user_id == owner_id))
        if tenant_id:
            return tenant_id
    return None


def business_today():
    try:
        return datetime.now(ZoneInfo(settings.DISPLAY_TZ)).date()
    except Exception:
        return datetime.now(timezone.utc).date()

def quota_config(db):
    row=db.scalar(select(TryOnQuotaSetting).order_by(TryOnQuotaSetting.updated_at.desc()))
    if not row:
        row=TryOnQuotaSetting(daily_limit=9,client_ceiling=9,service_charge=Decimal("0.00"),enabled=True); db.add(row); db.commit(); db.refresh(row)
    return row


GUEST_COOKIE = "mm_tryon_guest"
GUEST_TTL_DAYS = 30
GUEST_COOKIE_PATH = f"{settings.API_V1_PREFIX.rstrip('/')}/tryon"


def tryon_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
):
    """Resolve either a normal bearer account or this browser's opaque guest cookie."""
    if credentials:
        try:
            payload = decode_token(credentials.credentials)
        except Exception:
            raise HTTPException(401, "Invalid or expired access token")
        if payload.get("type") != "access":
            raise HTTPException(401, "Invalid token type")
        user = db.get(User, payload.get("sub"))
        if not user or not user.is_active:
            raise HTTPException(401, "Account is inactive")
        return user

    raw_token = request.cookies.get(GUEST_COOKIE)
    if not raw_token:
        raise HTTPException(401, "Start a kiosk Try-On session to continue")
    token_hash = guest_token_digest(raw_token)
    session = db.scalar(select(TryOnGuestSession).where(
        TryOnGuestSession.token_hash == token_hash,
        TryOnGuestSession.revoked_at.is_(None),
        TryOnGuestSession.expires_at > datetime.now(timezone.utc),
    ))
    if not session:
        raise HTTPException(401, "Kiosk session expired. Start a new Try-On session.")
    session.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    user = db.get(User, session.user_id)
    if not user or not user.is_active or user.role.code != "customer":
        raise HTTPException(401, "Kiosk session is no longer available")
    return user


@router.post("/guest/session")
def start_guest_session(request: Request, response: Response, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    raw_token = request.cookies.get(GUEST_COOKIE)
    if raw_token:
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        session = db.scalar(select(TryOnGuestSession).where(
            TryOnGuestSession.token_hash == token_hash,
            TryOnGuestSession.revoked_at.is_(None),
            TryOnGuestSession.expires_at > now,
        ))
        if session:
            session.last_seen_at = now
            user = db.get(User, session.user_id)
            if user and user.is_active:
                db.commit()
                return {"guest": True, "guest_id": session.id, "user_id": user.id, "expires_at": session.expires_at}
    ip = request.client.host if request.client else None
    if ip:
        recent_count = int(db.scalar(select(func.count(TryOnGuestSession.id)).where(
            TryOnGuestSession.ip_address == ip,
            TryOnGuestSession.created_at > now - timedelta(hours=1),
        )) or 0)
        if recent_count >= 20:
            raise HTTPException(429, "Too many new kiosk sessions from this network. Please try again later.")
    customer_role = db.scalar(select(Role).where(Role.code == "customer"))
    if not customer_role:
        raise HTTPException(503, "Customer role is not configured")
    from uuid import uuid4
    user = User(
        email=f"kiosk-{uuid4().hex}@guest.menmozhi.invalid",
        full_name="Kiosk Guest",
        password_hash=hash_password(secrets.token_urlsafe(48)),
        role_id=customer_role.id,
        is_active=True,
        is_verified=False,
    )
    db.add(user)
    db.flush()
    raw_token = new_guest_token()
    session = TryOnGuestSession(
        user_id=user.id,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        ip_address=ip,
        user_agent=(request.headers.get("user-agent") or "")[:1000],
        device_type="kiosk",
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=GUEST_TTL_DAYS),
    )
    db.add(session)
    db.commit()
    response.set_cookie(
        GUEST_COOKIE, raw_token, max_age=GUEST_TTL_DAYS * 86400,
        httponly=True, secure=settings.APP_ENV.lower() == "production",
        samesite="lax", path=GUEST_COOKIE_PATH,
    )
    return {"guest": True, "guest_id": session.id, "user_id": user.id, "expires_at": session.expires_at}


@router.delete("/guest/session")
def end_guest_session(request: Request, response: Response, db: Session = Depends(get_db)):
    raw_token = request.cookies.get(GUEST_COOKIE)
    if raw_token:
        session = db.scalar(select(TryOnGuestSession).where(
            TryOnGuestSession.token_hash == guest_token_digest(raw_token),
            TryOnGuestSession.revoked_at.is_(None),
        ))
        if session:
            session.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie(GUEST_COOKIE, path=GUEST_COOKIE_PATH)
    return {"ended": True}


@router.get("/consent")
def get_photo_consent(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    row=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    return {"ai_photo_processing":bool(row.ai_photo_processing) if row else False,
            "photo_server_storage":bool(row.photo_server_storage) if row else False,
            "policy_version":row.policy_version if row else "2026-12-06-v1",
            "updated_at":row.updated_at if row else None,
            "withdrawn_at":row.withdrawn_at if row else None}

@router.post("/track-click")
def track_tryon_click(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    """Record the moment an identified shopper opens product Virtual Try-On."""
    product_id=str(payload.get("product_id") or "").strip()
    if not product_id:
        raise HTTPException(400,"A product ID is required to track a Try-On click")
    product=db.scalar(select(Product).where(
        Product.id==product_id,Product.vto_eligible.is_(True),
        Product.is_published.is_(True),Product.status=="approved",
        Product.is_archived.is_(False),
    ))
    if not product or not vto_category_allowed(db.get(Category,product.category_id) if product.category_id else None):
        raise HTTPException(404,"This product is not available for Virtual Try-On")
    tenant_slug=str(payload.get("tenant_slug") or "").strip() or None
    if tenant_slug:
        tenant=resolve_public_tenant(db,tenant_slug)
        if effective_product_tenant_id(db,product)!=tenant.id:
            raise HTTPException(404,"This product is not part of the selected retailer store")
    elif user.role.code in ("admin","end_user","staff","manager"):
        tenant=tenant_for_user(db,user)
        if effective_product_tenant_id(db,product)!=tenant.id:
            raise HTTPException(404,"This product is not part of your retailer store")
    if user.role.code not in ("customer","admin","end_user","staff","manager"):
        raise HTTPException(403,"This account cannot use product Virtual Try-On")
    if not tenant:
        tenant=db.get(Tenant,effective_product_tenant_id(db,product))
    feature=tenant_setting(db,tenant.id,"virtual_tryon",{}) if tenant else {}
    if not feature.get("enabled",False) or not feature.get("retailer_enabled",False):
        raise HTTPException(403,"Virtual Try-On is not enabled by this retailer.")
    variant_id=str(payload.get("variant_id") or "").strip() or None
    variant=db.scalar(select(ProductVariant).where(
        ProductVariant.id==variant_id,ProductVariant.product_id==product.id,
        ProductVariant.is_active.is_(True),
    )) if variant_id else None
    if variant_id and not variant:
        raise HTTPException(400,"The selected product variant is no longer available")
    price=(variant.selling_price if variant and variant.selling_price is not None
           else product.discount_price if product.discount_price is not None
           else product.selling_price)
    is_guest=bool(user.email and user.email.endswith("@guest.menmozhi.invalid"))
    db.add(CommerceActivityEvent(
        user_id=user.id,tenant_id=tenant.id,event_type="tryon_clicked",product_id=product.id,
        variant_id=variant.id if variant else None,product_name=product.name[:220],
        sku=(variant.sku if variant else product.sku),
        variant_name=variant.name if variant else None,quantity=1,
        unit_price=price,currency=product.currency or "INR",
        extra_data={"source":str(payload.get("source") or "product_tryon_entry")[:60],
                    "guest_session":is_guest},
    ))
    db.commit()
    return {"tracked":True,"event_type":"tryon_clicked","product_id":product.id}


@router.put("/consent")
def update_photo_consent(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    ai=payload.get("ai_photo_processing"); storage=payload.get("photo_server_storage",False)
    if not isinstance(ai,bool) or not isinstance(storage,bool):
        raise HTTPException(400,"Both consent choices must be explicit true/false values")
    if storage and not ai:
        raise HTTPException(400,"Photo storage consent requires AI photo-processing consent")
    row=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    now=datetime.now(timezone.utc)
    if not row:
        row=UserPrivacyConsent(user_id=user.id,source="settings",policy_version="2026-12-06-v1"); db.add(row)
    row.ai_photo_processing=ai; row.photo_server_storage=storage if ai else False
    row.policy_version="2026-12-06-v1"; row.updated_at=now; row.source="settings"
    row.consented_at=now if ai else row.consented_at
    row.withdrawn_at=None if ai else now
    row.ip_address=None; row.user_agent=None
    db.commit()
    return {"ai_photo_processing":row.ai_photo_processing,"photo_server_storage":row.photo_server_storage,
            "policy_version":row.policy_version,"updated_at":row.updated_at,"withdrawn_at":row.withdrawn_at}

@router.delete("/my-data")
def delete_my_tryon_data(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    """Revoke photo permissions and delete this customer's retained originals and generated previews."""
    from app.models import UserPrivacyConsent
    now=datetime.now(timezone.utc)
    consent=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    if consent:
        consent.ai_photo_processing=False; consent.photo_server_storage=False
        consent.withdrawn_at=now; consent.updated_at=now; consent.source="privacy_delete_request"
    jobs=db.scalars(select(TryOnJob).where(TryOnJob.shopper_id==user.id)).all()
    upload_root=TRYON_UPLOADS.resolve(); result_root=TRYON_RESULTS.resolve()
    deleted_originals=0; deleted_previews=0
    for job in jobs:
        if job.status in ("queued", "processing"):
            job.status="failed"; job.error_message="Cancelled because customer withdrew photo-processing consent"; job.completed_at=now
        source_paths=set([job.customer_image_path] + list((job.customer_images or {}).values()))
        if job.garment_image_path: source_paths.add(job.garment_image_path)
        for source_name in source_paths:
            try:
                source=Path(source_name).resolve()
                if source.parent==upload_root and source.is_file(): source.unlink(); deleted_originals+=1
            except Exception: pass
        job.customer_image_path="[deleted by customer request]"; job.customer_images=None; job.garment_image_path=None
        try:
            if job.result_image_path:
                result=Path(job.result_image_path).resolve()
                if result.parent==result_root and result.is_file(): result.unlink(); deleted_previews+=1
        except Exception: pass
        for result_name in (job.result_images or {}).values():
            try:
                result=Path(result_name).resolve()
                if result.parent==result_root and result.is_file(): result.unlink(); deleted_previews+=1
            except Exception: pass
        job.result_image_path=None; job.result_images=None
    db.commit()
    return {"deleted":True,"original_photos_deleted":deleted_originals,"generated_previews_deleted":deleted_previews,
            "ai_photo_processing":False,"photo_server_storage":False}

@router.post("/jobs")
async def create_job(
    product_id:str=Form(""),
    tenant_slug:str=Form(""),
    customer_images:list[UploadFile]=File(...),
    selected_views:str=Form("[\"front\"]"),
    garment_image:UploadFile|None=File(None),
    idempotency_key:str=Header(...,alias="Idempotency-Key"),
    user:User=Depends(tryon_actor),db:Session=Depends(get_db)
):
    if user.role.code not in ("customer","admin","super_admin","end_user"): raise HTTPException(403,"Your account role is not permitted to use Virtual Try-On")
    consent=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    if not consent or not consent.ai_photo_processing:
        raise HTTPException(403,"AI photo-processing consent is required. Please review and accept the photo-processing terms before using Virtual Try-On.")
    existing=db.scalar(select(TryOnJob).where(TryOnJob.idempotency_key==idempotency_key))
    if existing:
        if existing.shopper_id != user.id: raise HTTPException(409,"Idempotency key has already been used")
        return {"job_id":existing.id,"status":existing.status,"reused":True}
    try: views=__import__("json").loads(selected_views)
    except Exception: raise HTTPException(400,"Selected views must be valid JSON")
    single_view=["front"]
    four_views=["front","back","left","right"]
    if not isinstance(views,list) or views not in (single_view,four_views):
        raise HTTPException(400,"Choose either Single view (Front) or Four views (Front, Back, Left and Right)")
    if len(customer_images)!=len(views): raise HTTPException(400,"Capture one customer photo for each selected view")
    cfg=quota_config(db)
    if not cfg.enabled: raise HTTPException(503,"Virtual Try-On is temporarily unavailable")
    selected_slug=(tenant_slug or "").strip() or None
    selected_tenant=resolve_public_tenant(db,selected_slug) if selected_slug else None
    if not selected_tenant and user.role.code in ("admin","end_user","staff","manager"):
        selected_tenant=tenant_for_user(db,user)
    product=None
    if product_id:
        product=db.scalar(select(Product).where(Product.id==product_id,Product.is_published.is_(True),Product.status=="approved",Product.is_archived.is_(False),Product.vto_eligible.is_(True)))
        if not product or not vto_category_allowed(db.get(Category,product.category_id) if product.category_id else None): raise HTTPException(404,"Product is not available for Virtual Try-On")
        if not selected_tenant:
            selected_tenant=db.get(Tenant,effective_product_tenant_id(db,product))
        if not selected_tenant or effective_product_tenant_id(db,product)!=selected_tenant.id:
            raise HTTPException(404,"This product is not part of the selected retailer store")
    if product:
        feature=tenant_setting(db,selected_tenant.id,"virtual_tryon",{})
        if not feature.get("enabled",False) or not feature.get("retailer_enabled",False):
            raise HTTPException(403,"Virtual Try-On is not enabled by this retailer.")
    # A physical in-store garment is now shown in the same customer photo. The
    # optional garment_image field remains for compatibility with older clients.
    single_image_physical = product is None and garment_image is None
    if product and garment_image:
        raise HTTPException(400,"Choose either a catalogue product or a physical garment image, not both")
    uploads={}; saved=[]
    async def save_image(upload:UploadFile, prefix:str):
        mime=upload.content_type or ""
        if mime not in ALLOWED: raise HTTPException(415,"Upload JPG, PNG or WEBP images")
        raw=await upload.read()
        if not raw or len(raw)>12*1024*1024: raise HTTPException(413,"Each image must be between 1 byte and 12 MB")
        try:
            from io import BytesIO
            im=Image.open(BytesIO(raw)); im.verify()
        except (UnidentifiedImageError,OSError): raise HTTPException(400,"Invalid image file")
        path=UPLOAD/f"{prefix}-{uuid.uuid4()}.{ALLOWED[mime]}"; path.write_bytes(raw); saved.append(path)
        return str(path)
    try:
        for view,upload in zip(views,customer_images): uploads[view]=await save_image(upload,f"customer-{view}")
        garment_path=await save_image(garment_image,"garment") if garment_image else None
    except Exception:
        for f in saved: f.unlink(missing_ok=True)
        raise
    today=business_today()
    usage=db.scalar(select(TryOnDailyUsage).where(
        TryOnDailyUsage.shopper_id==user.id,
        TryOnDailyUsage.usage_date==today
    ).with_for_update())
    if usage is None:
        usage=TryOnDailyUsage(shopper_id=user.id,usage_date=today,successful_count=0)
        db.add(usage)
        db.flush()
    used=int(usage.successful_count or 0)

    pending_jobs=db.scalars(select(TryOnJob).where(
        TryOnJob.shopper_id==user.id,
        TryOnJob.quota_date==today,
        TryOnJob.status.in_(["queued","processing"])
    )).all()
    free_pending=sum(max(0,len(j.selected_views or ["front"])-int(j.credit_units or 0)) for j in pending_jobs)

    is_super_admin=user.role.code=="super_admin"
    has_daily_allowance=user.role.code=="customer"
    free_remaining=max(0,cfg.daily_limit-used-free_pending) if has_daily_allowance else 0
    free_units=min(free_remaining,len(views)) if has_daily_allowance else 0
    paid_units=len(views)-free_units

    # Retailer service credits apply only when a non-zero per-view charge is configured.
    charge=Decimal(str(cfg.service_charge or 0))*paid_units
    if charge>0:
        service_wallet=db.scalar(select(ClientServiceWallet).with_for_update().order_by(ClientServiceWallet.updated_at.desc()))
        if not service_wallet or Decimal(str(service_wallet.balance))<charge:
            for f in saved: f.unlink(missing_ok=True)
            raise HTTPException(402,"Retailer service credits are insufficient for the selected views. Please contact the store.")

    ai_wallet=None
    legacy_paid_units=0
    purchased_input_units=0
    purchased_output_units=0
    if paid_units>0:
        ai_wallet=_ai_wallet(db,user.id,lock=True)
        # Existing assigned AI credits remain an all-in per-output allowance.
        # New bundles count each edit input (customer plus product/garment reference)
        # separately from each generated output.
        reservation=calculate_purchased_reservation(
            paid_units,ai_wallet.balance,ai_wallet.input_images_balance,ai_wallet.output_images_balance,
            inputs_per_output=1 if single_image_physical else 2,
        )
        legacy_paid_units=reservation["legacy_used"]
        purchased_input_units=reservation["purchased_input_images"]
        purchased_output_units=reservation["purchased_output_images"]
        available_input=reservation["available_input_images"]
        available_output=reservation["available_output_images"]
        if not reservation["sufficient"]:
            for f in saved: f.unlink(missing_ok=True)
            raise HTTPException(402,detail={
                "message":"Your assigned Virtual Try-On credits have been used. Add image credits to continue.",
                "required":str(paid_units),
                "available":str(ai_wallet.balance),
                "daily_remaining":free_remaining,
                "available_input_images":available_input,
                "available_output_images":available_output,
                "required_input_images":purchased_input_units,
                "required_output_images":purchased_output_units,
                "top_up_required":True,
            })
    first_path=uploads[views[0]]
    job=TryOnJob(
        shopper_id=user.id,product_id=product.id if product else None,tenant_id=selected_tenant.id if selected_tenant else (product.tenant_id if product else None),status="queued",idempotency_key=idempotency_key,
        customer_image_path=first_path,customer_images=uploads,garment_image_path=garment_path,selected_views=views,
        photo_storage_consent=bool(consent.photo_server_storage),charge_amount=charge,credit_units=paid_units,
        legacy_credit_units=legacy_paid_units,purchased_input_units=purchased_input_units,
        purchased_output_units=purchased_output_units,input_image_count=len(views)*(1 if single_image_physical else 2),
        output_image_count=len(views),quota_date=today
    )
    db.add(job); db.flush()
    if legacy_paid_units and ai_wallet:
        legacy_charge=Decimal(legacy_paid_units)
        ai_wallet.balance=Decimal(str(ai_wallet.balance))-legacy_charge
        db.add(AICreditTransaction(wallet_id=ai_wallet.id,actor_user_id=user.id,amount=-legacy_charge,balance_after=ai_wallet.balance,kind="tryon_reservation",reference=job.id,description=f"Reserved {legacy_paid_units} legacy assigned Try-On image credit(s)"))
    if purchased_output_units and ai_wallet:
        ai_wallet.input_images_balance=max(0,int(ai_wallet.input_images_balance or 0)-purchased_input_units)
        ai_wallet.output_images_balance=max(0,int(ai_wallet.output_images_balance or 0)-purchased_output_units)
        db.add(AICreditTransaction(wallet_id=ai_wallet.id,actor_user_id=user.id,amount=-Decimal(purchased_output_units),balance_after=ai_wallet.balance,kind="tryon_purchased_reservation",reference=job.id,description=f"Reserved {purchased_input_units} purchased input and {purchased_output_units} purchased output image credits",input_images_delta=-purchased_input_units,output_images_delta=-purchased_output_units,input_images_after=int(ai_wallet.input_images_balance or 0),output_images_after=int(ai_wallet.output_images_balance or 0)))
    db.commit(); db.refresh(job)
    try:
        q=Queue("tryon",connection=Redis.from_url(settings.VALKEY_URL))
        q.enqueue("app.services.tryon_worker.process_tryon",job.id,job_timeout=1200,result_ttl=86400,failure_ttl=604800)
    except Exception:
        job.status="failed"; job.error_message="Queue unavailable"; job.completed_at=datetime.now(timezone.utc)
        refund_wallet=_ai_wallet(db,user.id,lock=True)
        legacy_refund=Decimal(job.legacy_credit_units or 0)
        if legacy_refund>0:
            refund_wallet.balance=Decimal(str(refund_wallet.balance))+legacy_refund
            db.add(AICreditTransaction(wallet_id=refund_wallet.id,actor_user_id=user.id,amount=legacy_refund,balance_after=refund_wallet.balance,kind="tryon_refund",reference=job.id,description="Refund for unavailable processing queue"))
        if int(job.purchased_input_units or 0)>0 or int(job.purchased_output_units or 0)>0:
            refund_wallet.input_images_balance=int(refund_wallet.input_images_balance or 0)+int(job.purchased_input_units or 0)
            refund_wallet.output_images_balance=int(refund_wallet.output_images_balance or 0)+int(job.purchased_output_units or 0)
            db.add(AICreditTransaction(wallet_id=refund_wallet.id,actor_user_id=user.id,amount=Decimal(int(job.purchased_output_units or 0)),balance_after=refund_wallet.balance,kind="tryon_purchased_refund",reference=job.id,description="Refund purchased input/output image credits because the processing queue was unavailable",input_images_delta=int(job.purchased_input_units or 0),output_images_delta=int(job.purchased_output_units or 0),input_images_after=int(refund_wallet.input_images_balance or 0),output_images_after=int(refund_wallet.output_images_balance or 0)))
        db.commit()
        if not consent.photo_server_storage:
            for f in saved: f.unlink(missing_ok=True)
        raise HTTPException(503,"Try-On queue is unavailable; no quota or service credits were consumed")
    return {"job_id":job.id,"status":job.status,"selected_views":views,"reserved_image_credits":paid_units,"included_daily_views":free_units,"paid_views":paid_units,"used":used,"pending":free_pending+free_units,"limit":cfg.daily_limit,"remaining":max(0,free_remaining-free_units)}

def can_read_tryon_job(job:TryOnJob,user:User,db:Session)->bool:
    if job.shopper_id==user.id:
        return True
    if user.role.code=="super_admin":
        owner=db.get(User,job.shopper_id)
        return bool(owner and owner.role.code!="super_admin")
    if not (user.role.code in ("admin","manager","staff","end_user") or has_permission(db,user,"orders.view")):
        return False
    tenant=tenant_for_user(db,user)
    if job.tenant_id:
        return job.tenant_id==tenant.id
    owner=db.get(User,job.shopper_id)
    product=db.get(Product,job.product_id) if job.product_id else None
    return bool((owner and owner.tenant_id==tenant.id) or (product and product.tenant_id==tenant.id))


@router.get("/jobs/{job_id}")
def job_status(job_id:str,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or not can_read_tryon_job(job,user,db): raise HTTPException(404,"Job not found")
    urls={v:f"/tryon/jobs/{job.id}/results/{v}" for v in (job.result_images or {})}
    if not urls and job.result_image_path: urls={"front":f"/tryon/jobs/{job.id}/result"}
    provider=job.provider_usage or {}
    return {"job_id":job.id,"status":job.status,"selected_views":job.selected_views or ["front"],"result_urls":urls,
            "result_url":next(iter(urls.values()),None),"error":("We could not complete this fitting. Please try again." if job.status=="failed" else None),"created_at":job.created_at,"completed_at":job.completed_at,
            "provider_stage":provider.get("stage","not_started"),"provider_current_view":provider.get("current_view"),
            "provider_completed_views":provider.get("completed_views",[])}

@router.get("/jobs/{job_id}/events")
def job_events(job_id:str,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or not can_read_tryon_job(job,user,db):
        raise HTTPException(404,"Job not found")
    urls={view:f"/tryon/jobs/{job.id}/results/{view}" for view in (job.result_images or {})}
    if not urls and job.result_image_path:
        urls={"front":f"/tryon/jobs/{job.id}/result"}
    provider=job.provider_usage or {}
    initial={"job_id":job.id,"status":job.status,"selected_views":job.selected_views or ["front"],
             "result_urls":urls,"result_url":next(iter(urls.values()),None),"error":("We could not complete this fitting. Please try again." if job.status=="failed" else None),
             "provider_stage":provider.get("stage","not_started"),
             "provider_current_view":provider.get("current_view"),
             "provider_completed_views":provider.get("completed_views",[]),
             }
    db.close()
    return StreamingResponse(redis_event_stream(f"tryon:{job.id}",initial),
        media_type="text/event-stream",
        headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no","Connection":"keep-alive"})

@router.get("/jobs/{job_id}/results/{view}")
def job_view_result(job_id:str,view:str,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or not can_read_tryon_job(job,user,db): raise HTTPException(404,"Job not found")
    path=(job.result_images or {}).get(view)
    if not path: raise HTTPException(404,"Try-On view is not available")
    result=Path(path).resolve(); allowed=TRYON_RESULTS.resolve()
    if result.parent!=allowed or not result.is_file(): raise HTTPException(404,"Try-On result is not available")
    return FileResponse(result,media_type="image/png",filename=f"tryon-{job.id}-{view}.png")

@router.get("/jobs/{job_id}/result")
def job_result(job_id:str,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or not can_read_tryon_job(job,user,db): raise HTTPException(404,"Job not found")
    if job.status!="succeeded" or not job.result_image_path: raise HTTPException(404,"Try-On result is not available")
    result=Path(job.result_image_path).resolve(); allowed=TRYON_RESULTS.resolve()
    if result.parent!=allowed or not result.is_file(): raise HTTPException(404,"Try-On result is not available")
    return FileResponse(result,media_type="image/png",filename=f"tryon-{job.id}.png")

@router.get("/history")
def tryon_history(
    page:int=1,
    page_size:int=4,
    start_date:str|None=None,
    end_date:str|None=None,
    user:User=Depends(tryon_actor),
    db:Session=Depends(get_db),
):
    """Return a small page of owned try-on history, with optional date filtering."""
    page=max(1,page)
    page_size=min(20,max(1,page_size))
    date_filters=[]
    try:
        start=date.fromisoformat(start_date) if start_date else None
        end=date.fromisoformat(end_date) if end_date else None
    except ValueError:
        raise HTTPException(400,"History dates must use YYYY-MM-DD")
    if start and end and start>end:
        raise HTTPException(400,"Start date must not be after end date")
    if start:
        date_filters.append(func.date(TryOnJob.created_at)>=start)
    if end:
        date_filters.append(func.date(TryOnJob.created_at)<=end)
    is_retail_admin=user.role.code in ("admin","super_admin","manager","staff","end_user","retailer") or has_permission(db,user,"orders.view")
    filters=list(date_filters)
    if user.role.code=="super_admin":
        # Platform administrators can review all tenant histories.
        pass
    elif is_retail_admin:
        tenant=tenant_for_user(db,user)
        tenant_user_ids=select(User.id).where(User.tenant_id==tenant.id)
        tenant_product_ids=select(Product.id).where(Product.tenant_id==tenant.id)
        filters.append(or_(
            TryOnJob.tenant_id==tenant.id,
            TryOnJob.shopper_id.in_(tenant_user_ids),
            TryOnJob.product_id.in_(tenant_product_ids),
        ))
    else:
        filters.append(TryOnJob.shopper_id==user.id)
    count_query=select(func.count(TryOnJob.id)).where(*filters)
    query=select(TryOnJob,User,Product).join(User,User.id==TryOnJob.shopper_id).outerjoin(Product,Product.id==TryOnJob.product_id).where(*filters)
    total=int(db.scalar(count_query) or 0)
    rows=db.execute(query.order_by(TryOnJob.created_at.desc()).offset((page-1)*page_size).limit(page_size)).all()
    items=[]
    for job,shopper,product in rows:
        tenant=db.get(Tenant,job.tenant_id) if job.tenant_id else None
        result_urls={view:f"/tryon/jobs/{job.id}/results/{view}" for view in (job.result_images or {})}
        if not result_urls and job.result_image_path:
            result_urls={"front":f"/tryon/jobs/{job.id}/result"}
        is_guest=bool(shopper.email and shopper.email.endswith("@guest.menmozhi.invalid"))
        item={
            "job_id":job.id,
            "status":job.status,
            "product_name":product.name if product else "In-store garment",
            "tenant_id":job.tenant_id or (product.tenant_id if product else getattr(shopper,"tenant_id",None)),
            "tenant_name":tenant.display_name if tenant else None,
            "selected_views":job.selected_views or ["front"],
            "input_image_count":int(job.input_image_count or len(job.selected_views or ["front"])),
            "output_image_count":int(job.output_image_count or len(job.selected_views or ["front"])),
            "legacy_credits_used":int(job.legacy_credit_units or job.credit_units or 0),
            "purchased_input_credits_used":int(job.purchased_input_units or 0),
            "purchased_output_credits_used":int(job.purchased_output_units or 0),
            "result_urls":result_urls,
            "created_at":job.created_at,
            "completed_at":job.completed_at,
            "error":("We could not complete this fitting. Please try again." if job.status=="failed" else None),
            "is_guest":is_guest,
        }
        if is_retail_admin:
            item.update({
                "shopper_id":shopper.id,
                "shopper_name":"Kiosk Guest" if is_guest else shopper.full_name,
                "shopper_email":None if is_guest else shopper.email,
                "shopper_phone":None if is_guest else shopper.phone,
            })
        items.append(item)
    return {
        "items":items,
        "page":page,
        "page_size":page_size,
        "total":total,
        "pages":(total+page_size-1)//page_size,
        "start_date":start.isoformat() if start else None,
        "end_date":end.isoformat() if end else None,
    }


@router.get("/me/usage")
def my_usage(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    cfg=quota_config(db); today=business_today()
    usage=db.scalar(select(TryOnDailyUsage).where(TryOnDailyUsage.shopper_id==user.id,TryOnDailyUsage.usage_date==today))
    used=usage.successful_count if usage else 0
    pending_jobs=db.scalars(select(TryOnJob).where(TryOnJob.shopper_id==user.id,TryOnJob.quota_date==today,TryOnJob.status.in_(["queued","processing"]))).all()
    pending=sum(max(0,len(j.selected_views or ["front"])-int(j.credit_units or 0)) for j in pending_jobs)
    wallet=_ai_wallet(db,user.id)
    is_super_admin=user.role.code=="super_admin"
    has_daily_allowance=user.role.code=="customer"
    is_wallet_only=not has_daily_allowance and not is_super_admin
    remaining=max(0,cfg.daily_limit-used-pending) if has_daily_allowance else 0
    purchased_views=min(max(0,int(wallet.input_images_balance or 0))//2,max(0,int(wallet.output_images_balance or 0)))
    available_views=remaining+int(wallet.balance)+purchased_views if has_daily_allowance else int(wallet.balance)+purchased_views
    total_tryons=int(db.scalar(select(func.count(TryOnJob.id)).where(TryOnJob.shopper_id==user.id)) or 0)
    successful_tryons=int(db.scalar(select(func.count(TryOnJob.id)).where(TryOnJob.shopper_id==user.id,TryOnJob.status=="succeeded")) or 0)
    total_inputs=int(db.scalar(select(func.coalesce(func.sum(TryOnJob.input_image_count),0)).where(TryOnJob.shopper_id==user.id)) or 0)
    total_outputs=int(db.scalar(select(func.coalesce(func.sum(TryOnJob.output_image_count),0)).where(TryOnJob.shopper_id==user.id,TryOnJob.status=="succeeded")) or 0)
    db.commit()
    return {"date":str(today),"daily_limit":cfg.daily_limit if has_daily_allowance else None,
            "used":used if has_daily_allowance else 0,"pending":pending if has_daily_allowance else 0,
            "remaining":remaining,"ai_credits":str(wallet.balance),"available_views":available_views,
            "input_images_balance":int(wallet.input_images_balance or 0),
            "output_images_balance":int(wallet.output_images_balance or 0),
            "total_tryons":total_tryons,"successful_tryons":successful_tryons,
            "total_input_images":total_inputs,"total_output_images":total_outputs,
            "is_guest":user.email.endswith("@guest.menmozhi.invalid"),
            "is_unlimited_daily":is_super_admin,"is_wallet_only":is_wallet_only}



def _ai_wallet(db, owner_id, lock=False):
    q=select(AICreditWallet).where(AICreditWallet.owner_user_id==owner_id)
    if lock:
        q=q.with_for_update()
    wallet=db.scalar(q)
    if not wallet:
        wallet=AICreditWallet(owner_user_id=owner_id,balance=Decimal("0.00"))
        db.add(wallet)
        db.flush()

    # A customer may have had a wallet created before email verification.
    # Grant starter images at the first verified wallet access, exactly once.
    owner=db.get(User,owner_id)
    if owner and owner.role.code=="customer" and owner.is_verified:
        starter_grant=db.scalar(
            select(AICreditTransaction.id)
            .where(
                AICreditTransaction.wallet_id==wallet.id,
                AICreditTransaction.kind=="starter_allocation",
            )
            .limit(1)
        )
        if not starter_grant:
            defaults=db.scalar(select(BusinessSetting).where(BusinessSetting.key=="ai_credit_defaults"))
            configured=defaults.value if defaults else {}
            input_count=max(0,int(configured.get("initial_input_images",0) or 0))
            output_count=max(0,int(configured.get("initial_output_images",0) or 0))
            if input_count or output_count:
                wallet.input_images_balance=int(wallet.input_images_balance or 0)+input_count
                wallet.output_images_balance=int(wallet.output_images_balance or 0)+output_count
                db.add(AICreditTransaction(
                    wallet_id=wallet.id,actor_user_id=owner_id,amount=Decimal("0.00"),
                    balance_after=wallet.balance,kind="starter_allocation",
                    reference="initial-customer-credits",
                    description="Initial customer image credits allocated by platform policy",
                    input_images_delta=input_count,output_images_delta=output_count,
                    input_images_after=int(wallet.input_images_balance),
                    output_images_after=int(wallet.output_images_balance),
                ))
    return wallet

@router.get("/credits/me")
def my_ai_credits(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    wallet=_ai_wallet(db,user.id)
    db.commit()
    txs=db.scalars(select(AICreditTransaction).where(AICreditTransaction.wallet_id==wallet.id).order_by(AICreditTransaction.created_at.desc()).limit(30)).all()
    purchases=db.scalars(select(TryOnCreditPurchase).where(TryOnCreditPurchase.owner_user_id==user.id).order_by(TryOnCreditPurchase.created_at.desc()).limit(20)).all()
    return {
        "balance":str(wallet.balance),
        "input_images_balance":int(wallet.input_images_balance or 0),
        "output_images_balance":int(wallet.output_images_balance or 0),
        "available_purchased_views":min(max(0,int(wallet.input_images_balance or 0))//2,max(0,int(wallet.output_images_balance or 0))),
        "transactions":[{"id":t.id,"amount":str(t.amount),"balance_after":str(t.balance_after),"kind":t.kind,"description":t.description,"created_at":t.created_at} for t in txs],
        "purchases":[{"id":p.id,"input_images":p.input_images,"output_images":p.output_images,"subtotal":str(p.subtotal),"gst_amount":str(p.gst_amount),"total_amount":str(p.total_amount),"status":p.status,"created_at":p.created_at,"paid_at":p.paid_at} for p in purchases],
    }


def _require_tryon_credit_role(user: User):
    if user.role.code not in ("customer","admin","super_admin","end_user"):
        raise HTTPException(403,"Your account role is not permitted to purchase Virtual Try-On credits")


def current_image_pricing(db:Session):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=="ai_image_pricing"))
    value=row.value if row else {}
    return {
        "model":str(value.get("model") or settings.OPENAI_IMAGE_MODEL),
        "input_image_price":Decimal("0.00"),
        "output_image_price":Decimal("1.20"),
        "gst_rate":Decimal(str(value.get("gst_rate","0.18"))),
    }

@router.post("/credits/quote")
def quote_tryon_credits(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    _require_tryon_credit_role(user)
    input_images,output_images=parse_image_counts(payload.get("input_images"),payload.get("output_images"))
    pricing=current_image_pricing(db)
    return tryon_credit_quote(input_images,output_images,
        input_image_price=pricing["input_image_price"],output_image_price=pricing["output_image_price"],
        gst_rate=pricing["gst_rate"],model=pricing["model"])


@router.post("/credits/orders")
def create_tryon_credit_order(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    _require_tryon_credit_role(user)
    input_images,output_images=parse_image_counts(payload.get("input_images"),payload.get("output_images"))
    pricing=current_image_pricing(db)
    quote=tryon_credit_quote(input_images,output_images,
        input_image_price=pricing["input_image_price"],output_image_price=pricing["output_image_price"],
        gst_rate=pricing["gst_rate"],model=pricing["model"])
    creds=menmozhi_credentials(db)
    payment_mode=creds["mode"]
    if not creds["webhook_secret"]:
        raise HTTPException(503,"Super Admin must configure the Menmozhi platform Razorpay webhook secret")
    if payment_mode=="live" and settings.APP_ENV.lower()!="production":
        raise HTTPException(503,"Live Razorpay top-ups require APP_ENV=production")
    wallet=_ai_wallet(db,user.id,lock=True)
    purchase_id=str(uuid.uuid4())
    amount_paise=int(Decimal(quote["total_amount"])*100)
    try:
        response=requests.post(
            f"{creds['api_base_url']}/v1/orders",
            auth=(creds["key_id"],creds["key_secret"]),
            json={
                "amount":amount_paise,
                "currency":"INR",
                "receipt":("VTO-"+purchase_id[:20]),
                "notes":{"purpose":"tryon_credit_topup","purchase_id":purchase_id,"owner_user_id":user.id},
            },
            timeout=20,
        )
        response.raise_for_status()
        gateway_order=response.json()
    except Exception:
        raise HTTPException(502,"Unable to create a Razorpay order. No credits were added.")
    purchase=TryOnCreditPurchase(
        id=purchase_id,wallet_id=wallet.id,owner_user_id=user.id,
        input_images=input_images,output_images=output_images,
        subtotal=Decimal(quote["subtotal"]),gst_amount=Decimal(quote["gst_amount"]),
        total_amount=Decimal(quote["total_amount"]),currency="INR",
        gateway_order_id=gateway_order["id"],status="created",
    )
    db.add(purchase)
    db.commit()
    return {
        "purchase_id":purchase.id,
        "summary":quote,
        "razorpay":{
            "key_id":creds["key_id"],"order_id":gateway_order["id"],
            "amount":gateway_order["amount"],"currency":gateway_order["currency"],
            "mode":payment_mode,
        },
    }


@router.post("/credits/verify")
def verify_tryon_credit_order(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    _require_tryon_credit_role(user)
    purchase=db.scalar(select(TryOnCreditPurchase).where(
        TryOnCreditPurchase.id==str(payload.get("purchase_id") or ""),
        TryOnCreditPurchase.owner_user_id==user.id,
    ).with_for_update())
    if not purchase:
        raise HTTPException(404,"Try-On credit purchase not found")
    payment_id=str(payload.get("razorpay_payment_id") or "")
    signature=str(payload.get("razorpay_signature") or "")
    client_order_id=str(payload.get("razorpay_order_id") or "")
    if purchase.status=="captured":
        if purchase.gateway_payment_id==payment_id:
            wallet=_ai_wallet(db,user.id)
            return {"verified":True,"already_credited":True,"input_images_balance":wallet.input_images_balance,"output_images_balance":wallet.output_images_balance}
        raise HTTPException(409,"This purchase has already been verified with another payment")
    if purchase.status!="created":
        raise HTTPException(409,"This Try-On credit order is no longer payable")
    if not payment_id or not signature:
        raise HTTPException(400,"Razorpay payment details are incomplete")
    if client_order_id and not hmac.compare_digest(client_order_id,purchase.gateway_order_id):
        raise HTTPException(409,"Razorpay returned an order reference that does not match this credit purchase. Please contact support before retrying payment.")
    creds=menmozhi_credentials(db)
    expected=hmac.new(
        creds["key_secret"].encode(),
        f"{purchase.gateway_order_id}|{payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected,signature):
        raise HTTPException(400,"Razorpay signature verification failed")
    try:
        response=requests.get(
            f"{creds['api_base_url']}/v1/payments/{payment_id}",
            auth=(creds["key_id"],creds["key_secret"]),timeout=15,
        )
        response.raise_for_status()
        payment=response.json()
    except Exception:
        raise HTTPException(502,"Unable to confirm Razorpay payment. The purchase remains pending.")
    try:
        verified_payment_id=verify_captured_payment(purchase,payment)
    except ValueError as error:
        raise HTTPException(409,str(error))
    if verified_payment_id!=payment_id:
        raise HTTPException(409,"Razorpay payment reference mismatch")
    wallet=_ai_wallet(db,user.id,lock=True)
    existing=db.scalar(select(TryOnCreditPurchase).where(
        TryOnCreditPurchase.gateway_payment_id==payment_id,
        TryOnCreditPurchase.id!=purchase.id,
    ))
    if existing:
        raise HTTPException(409,"This Razorpay payment has already been applied to another credit order")
    try:
        applied=apply_captured_image_credits(purchase,wallet,payment_id)
    except ValueError as error:
        raise HTTPException(409,str(error))
    if applied:
        db.add(AICreditTransaction(
            wallet_id=wallet.id,actor_user_id=user.id,amount=Decimal(purchase.output_images),
            balance_after=wallet.balance,kind="tryon_credit_purchase",reference=purchase.id,
            description=f"Razorpay top-up captured: {purchase.input_images} input and {purchase.output_images} output image credits; total INR {purchase.total_amount}",
            input_images_delta=int(purchase.input_images),output_images_delta=int(purchase.output_images),
            input_images_after=int(wallet.input_images_balance),output_images_after=int(wallet.output_images_balance),
        ))
    db.commit()
    return {
        "verified":True,"already_credited":False,
        "input_images_balance":wallet.input_images_balance,
        "output_images_balance":wallet.output_images_balance,
        "purchase_id":purchase.id,
    }


@router.post("/credits/failure")
def fail_tryon_credit_order(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    _require_tryon_credit_role(user)
    purchase=db.scalar(select(TryOnCreditPurchase).where(
        TryOnCreditPurchase.id==str(payload.get("purchase_id") or ""),
        TryOnCreditPurchase.owner_user_id==user.id,
    ).with_for_update())
    if not purchase:
        raise HTTPException(404,"Try-On credit purchase not found")
    if purchase.status=="created":
        purchase.status="failed"
        db.commit()
    return {"updated":True,"status":purchase.status}


@router.post("/credits/webhook")
async def tryon_credit_webhook(request:Request,db:Session=Depends(get_db),signature:str|None=Header(None,alias="X-Razorpay-Signature")):
    creds=menmozhi_credentials(db)
    raw=await request.body()
    secret=creds.get("webhook_secret")
    expected=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest() if secret else ""
    if not signature or not expected or not hmac.compare_digest(expected,signature):
        raise HTTPException(400,"Invalid Menmozhi AI-credit webhook signature")
    try: event=__import__("json").loads(raw.decode("utf-8"))
    except Exception: raise HTTPException(400,"Invalid Razorpay webhook payload")
    event_type=str(event.get("event") or "unknown")
    event_id,digest=event_identity(raw,request.headers.get("X-Razorpay-Event-Id"))
    ledger,duplicate=begin_webhook(db,"razorpay_menmozhi_ai_credits",event_id,event_type,digest)
    if duplicate: return {"received":True,"duplicate":True}
    entity=((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
    gateway_order=str(entity.get("order_id") or "")
    purchase=db.scalar(select(TryOnCreditPurchase).where(TryOnCreditPurchase.gateway_order_id==gateway_order).with_for_update()) if gateway_order else None
    if not purchase:
        finish_webhook(db,ledger,"ignored","No matching AI image-credit purchase")
        return {"received":True,"matched":False}
    if event_type=="payment.failed":
        if purchase.status=="created": purchase.status="failed"
        db.commit();finish_webhook(db,ledger,"processed")
        return {"received":True,"matched":True,"status":purchase.status}
    if event_type!="payment.captured":
        finish_webhook(db,ledger,"ignored")
        return {"received":True,"ignored":True}
    try: payment_id=verify_captured_payment(purchase,entity)
    except ValueError as error:
        finish_webhook(db,ledger,"failed",str(error))
        raise HTTPException(409,str(error))
    duplicate_payment=db.scalar(select(TryOnCreditPurchase).where(
        TryOnCreditPurchase.gateway_payment_id==payment_id,TryOnCreditPurchase.id!=purchase.id))
    if duplicate_payment:
        finish_webhook(db,ledger,"failed","Payment already applied to another image-credit purchase")
        raise HTTPException(409,"Razorpay payment has already been applied")
    wallet=db.scalar(select(AICreditWallet).where(AICreditWallet.id==purchase.wallet_id).with_for_update())
    if not wallet or wallet.owner_user_id!=purchase.owner_user_id:
        finish_webhook(db,ledger,"failed","Customer image-credit wallet is unavailable")
        raise HTTPException(409,"Customer image-credit wallet is unavailable")
    try: applied=apply_captured_image_credits(purchase,wallet,payment_id)
    except ValueError as error:
        finish_webhook(db,ledger,"failed",str(error))
        raise HTTPException(409,str(error))
    if applied:
        db.add(AICreditTransaction(wallet_id=wallet.id,actor_user_id=purchase.owner_user_id,
            amount=Decimal(purchase.output_images),balance_after=wallet.balance,kind="tryon_credit_purchase",
            reference=purchase.id,description=f"Menmozhi Razorpay webhook: {purchase.input_images} input and {purchase.output_images} output image credits",
            input_images_delta=int(purchase.input_images),output_images_delta=int(purchase.output_images),
            input_images_after=int(wallet.input_images_balance),output_images_after=int(wallet.output_images_balance)))
    db.commit();finish_webhook(db,ledger,"processed")
    return {"received":True,"credited":bool(applied),"input_images_balance":wallet.input_images_balance,
        "output_images_balance":wallet.output_images_balance}


@router.get("/admin/quota")
def get_tryon_quota(user:User=Depends(allow_roles("super_admin")),db:Session=Depends(get_db)):
    cfg=quota_config(db)
    return {"daily_limit":int(cfg.daily_limit),"enabled":bool(cfg.enabled)}


@router.put("/admin/quota")
def update_tryon_quota(payload:dict,user:User=Depends(allow_roles("super_admin")),db:Session=Depends(get_db)):
    try:
        daily_limit=int(payload.get("daily_limit",0))
    except (TypeError,ValueError):
        raise HTTPException(400,"Free Try-On allowance must be a whole number")
    if daily_limit<0 or daily_limit>1000:
        raise HTTPException(400,"Free Try-On allowance must be between 0 and 1,000 per customer per day")
    cfg=quota_config(db)
    cfg.daily_limit=daily_limit
    db.commit()
    return {"saved":True,"daily_limit":int(cfg.daily_limit),"enabled":bool(cfg.enabled)}


@router.get("/admin/credits/defaults")
def get_ai_credit_defaults(user:User=Depends(allow_roles("super_admin")),db:Session=Depends(get_db)):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=="ai_credit_defaults"))
    value=row.value if row else {}
    return {"initial_input_images":int(value.get("initial_input_images",0) or 0),
        "initial_output_images":int(value.get("initial_output_images",0) or 0)}

@router.put("/admin/credits/defaults")
def set_ai_credit_defaults(payload:dict,user:User=Depends(allow_roles("super_admin")),db:Session=Depends(get_db)):
    try:
        input_count=int(payload.get("initial_input_images",0))
        output_count=int(payload.get("initial_output_images",0))
    except (TypeError,ValueError):
        raise HTTPException(400,"Initial credit allowances must be whole image counts")
    if min(input_count,output_count)<0 or max(input_count,output_count)>50000:
        raise HTTPException(400,"Initial image credits must be between 0 and 50,000")
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key=="ai_credit_defaults"))
    if row is None: row=BusinessSetting(key="ai_credit_defaults",value={});db.add(row)
    row.value={"initial_input_images":input_count,"initial_output_images":output_count}
    db.commit()
    return {"saved":True,**row.value}


@router.get("/admin/credits/wallets")
def list_ai_credit_wallets(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    if user.role.code not in ("admin","super_admin","end_user"):
        raise HTTPException(403,"Insufficient role permissions")
    if user.role.code=="end_user" and not has_permission(db,user,"tryon.credits.allocate"):
        raise HTTPException(403,"Missing permission: tryon.credits.allocate")
    candidates=db.scalars(select(User).order_by(User.created_at.desc())).all()
    if user.role.code=="super_admin":
        users=[u for u in candidates if u.role.code in ("admin","end_user") or (u.role.code=="super_admin" and u.id==user.id)]
    else:
        tenant_id=user.retailer_id or user.id
        users=[u for u in candidates if u.role.code=="customer" and (u.retailer_id==tenant_id or u.parent_user_id==user.id)]
    rows=[]
    for target in users:
        wallet=_ai_wallet(db,target.id)
        rows.append({"user_id":target.id,"name":target.full_name,"email":target.email,"role":target.role.code,
            "balance":str(wallet.balance),"input_images_balance":int(wallet.input_images_balance or 0),
            "output_images_balance":int(wallet.output_images_balance or 0)})
    own=_ai_wallet(db,user.id)
    db.commit()
    return {"own_balance":str(own.balance),
        "own_input_images_balance":int(own.input_images_balance or 0),
        "own_output_images_balance":int(own.output_images_balance or 0),"users":rows}

@router.post("/admin/credits/allocate-images")
def allocate_ai_image_credits(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    try:
        input_count=int(payload.get("input_images",0))
        output_count=int(payload.get("output_images",0))
    except (TypeError,ValueError):
        raise HTTPException(400,"Image credit allocations must be whole numbers")
    if min(input_count,output_count)<0 or max(input_count,output_count)>50000 or input_count+output_count==0:
        raise HTTPException(400,"Allocate at least one input or output image credit (maximum 50,000 each)")
    target=db.get(User,str(payload.get("user_id") or ""))
    if not target or not target.is_active: raise HTTPException(404,"Target account not found or inactive")
    if user.role.code=="super_admin":
        if target.role.code not in ("admin","end_user","customer"):
            raise HTTPException(403,"Super Admin can allocate image credits to retailers, staff or customers")
        kind="super_admin_image_allocation"
    elif user.role.code in ("admin","end_user"):
        if user.role.code=="end_user" and not has_permission(db,user,"tryon.credits.allocate"):
            raise HTTPException(403,"Missing permission: tryon.credits.allocate")
        tenant_id=user.retailer_id or user.id
        if target.role.code!="customer" or not (target.retailer_id==tenant_id or target.parent_user_id==user.id):
            raise HTTPException(403,"Retailers can allocate image credits only to their own customers")
        kind="retailer_image_alloc"
    else:
        raise HTTPException(403,"This account cannot allocate image credits")
    source=None
    if user.role.code!="super_admin":
        source=_ai_wallet(db,user.id,lock=True)
        if int(source.input_images_balance or 0)<input_count or int(source.output_images_balance or 0)<output_count:
            raise HTTPException(402,"Retailer wallet does not have enough input/output image credits")
        source.input_images_balance=int(source.input_images_balance or 0)-input_count
        source.output_images_balance=int(source.output_images_balance or 0)-output_count
        db.add(AICreditTransaction(wallet_id=source.id,actor_user_id=user.id,amount=Decimal("0.00"),
            balance_after=source.balance,kind="image_allocation_debit",reference=target.id,
            description=f"Allocated {input_count} input and {output_count} output image credits to {target.email}",
            input_images_delta=-input_count,output_images_delta=-output_count,
            input_images_after=source.input_images_balance,output_images_after=source.output_images_balance))
    dest=_ai_wallet(db,target.id,lock=True)
    dest.input_images_balance=int(dest.input_images_balance or 0)+input_count
    dest.output_images_balance=int(dest.output_images_balance or 0)+output_count
    db.add(AICreditTransaction(wallet_id=dest.id,actor_user_id=user.id,amount=Decimal("0.00"),
        balance_after=dest.balance,kind=kind,reference=user.id,
        description=f"{input_count} input and {output_count} output image credits allocated by {user.email}",
        input_images_delta=input_count,output_images_delta=output_count,
        input_images_after=dest.input_images_balance,output_images_after=dest.output_images_balance))
    db.commit()
    return {"allocated":True,"recipient":target.email,"input_images_balance":dest.input_images_balance,
        "output_images_balance":dest.output_images_balance,
        "remaining_input_images":int(source.input_images_balance) if source else None,
        "remaining_output_images":int(source.output_images_balance) if source else None}


@router.post("/admin/credits/allocate")
def allocate_ai_credits(payload:dict,user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    target_id=str(payload.get("user_id") or "")
    try: amount=Decimal(str(payload.get("credits")))
    except Exception: raise HTTPException(400,"Enter a valid credit amount")
    if amount<=0 or amount>Decimal("1000000"): raise HTTPException(400,"Credits must be greater than zero and within the allocation limit")
    target=db.get(User,target_id)
    if not target or not target.is_active: raise HTTPException(404,"Target account not found or inactive")
    if user.role.code=="super_admin":
        if target.role.code not in ("admin","end_user") and not (target.role.code=="super_admin" and target.id==user.id):
            raise HTTPException(403,"Super Admin can allocate credits to self, Admin or authorised staff accounts")
        kind="super_admin_self_allocation" if target.id==user.id else "super_admin_allocation"
    elif user.role.code in ("admin","end_user"):
        if user.role.code=="end_user" and not has_permission(db,user,"tryon.credits.allocate"):
            raise HTTPException(403,"Missing permission: tryon.credits.allocate")
        if target.role.code!="customer": raise HTTPException(403,"Admins and authorised staff can allocate credits only to customers")
        kind="customer_allocation"
    else:
        raise HTTPException(403,"Insufficient role permissions")
    dest=_ai_wallet(db,target.id,lock=True)
    if user.role.code!="super_admin":
        source=_ai_wallet(db,user.id,lock=True)
        if Decimal(str(source.balance))<amount: raise HTTPException(402,"Your retailer AI-credit wallet does not have enough credits to transfer. Ask the Super Admin to allocate credits to your retailer account first.")
        source.balance=Decimal(str(source.balance))-amount
        db.add(AICreditTransaction(wallet_id=source.id,actor_user_id=user.id,amount=-amount,balance_after=source.balance,kind="allocation_debit",reference=target.id,description=f"Allocated {amount} credits to {target.email}"))
    dest.balance=Decimal(str(dest.balance))+amount
    db.add(AICreditTransaction(wallet_id=dest.id,actor_user_id=user.id,amount=amount,balance_after=dest.balance,kind=kind,reference=user.id,description=f"Credits allocated by {user.email}"))
    db.commit()
    return {"allocated":str(amount),"recipient":target.email,"recipient_balance":str(dest.balance),"remaining_balance":str(_ai_wallet(db,user.id).balance)}

@router.get("/admin/credits/transactions")
def ai_credit_transactions(user:User=Depends(tryon_actor),db:Session=Depends(get_db)):
    if user.role.code not in ("admin","super_admin","end_user"):
        raise HTTPException(403,"Insufficient role permissions")
    wallet=_ai_wallet(db,user.id)
    db.commit()
    txs=db.scalars(select(AICreditTransaction).where(AICreditTransaction.wallet_id==wallet.id).order_by(AICreditTransaction.created_at.desc()).limit(100)).all()
    return [{"id":t.id,"amount":str(t.amount),"balance_after":str(t.balance_after),"kind":t.kind,"description":t.description,"created_at":t.created_at} for t in txs]

@router.get("/admin/overview")
def admin_overview(user:User=Depends(allow_roles("admin","super_admin")),db:Session=Depends(get_db)):
    cfg=quota_config(db); wallet=db.scalar(select(ClientServiceWallet).order_by(ClientServiceWallet.updated_at.desc()))
    counts={s:db.scalar(select(func.count()).select_from(TryOnJob).where(TryOnJob.status==s)) or 0 for s in ["queued","processing","succeeded","failed"]}
    return {"quota":{"daily_limit":cfg.daily_limit,"client_ceiling":cfg.client_ceiling,"service_charge":str(cfg.service_charge)},"wallet_balance":str(wallet.balance) if wallet else "0.00","jobs":counts}

@router.put("/admin/settings")
def update_settings(payload:dict,user:User=Depends(allow_roles("admin","super_admin")),db:Session=Depends(get_db)):
    cfg=quota_config(db)
    if "daily_limit" in payload:
        limit=int(payload["daily_limit"])
        if limit<0 or limit>cfg.client_ceiling: raise HTTPException(400,"Daily limit exceeds the contracted client ceiling")
        cfg.daily_limit=limit
    db.commit()
    return {"daily_limit":cfg.daily_limit,"client_ceiling":cfg.client_ceiling}

@router.post("/super-admin/wallet/adjust")
def adjust_wallet(payload:dict,user:User=Depends(allow_roles("super_admin")),db:Session=Depends(get_db)):
    wallet=db.scalar(select(ClientServiceWallet).with_for_update().order_by(ClientServiceWallet.updated_at.desc()))
    if not wallet: wallet=ClientServiceWallet(balance=Decimal("0.00")); db.add(wallet); db.flush()
    amount=Decimal(str(payload.get("amount","0")))
    if amount==0 or not payload.get("reason"): raise HTTPException(400,"Non-zero amount and reason are required")
    new=Decimal(str(wallet.balance))+amount
    if new<0: raise HTTPException(400,"Wallet balance cannot become negative")
    wallet.balance=new
    tx=ClientCreditTransaction(wallet_id=wallet.id,amount=amount,balance_after=new,kind="manual_adjustment",description=str(payload["reason"]))
    db.add(tx); db.commit()
    return {"balance":str(new),"transaction_id":tx.id}
