from datetime import datetime, timezone, date
from pathlib import Path
from decimal import Decimal
import uuid, hashlib
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Header
from fastapi.responses import FileResponse
from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session
from redis import Redis
from rq import Queue
from PIL import Image, UnidentifiedImageError
from app.core.database import get_db
from app.core.config import settings
from app.models import User, Product, TryOnJob, TryOnQuotaSetting, TryOnDailyUsage, ClientServiceWallet, ClientCreditTransaction, UserPrivacyConsent
from app.api.deps import current_user, allow_roles
router=APIRouter(prefix="/tryon",tags=["virtual-try-on"])
UPLOAD=Path("/app/uploads/tryon")
UPLOAD.mkdir(parents=True,exist_ok=True)
ALLOWED={"image/jpeg":"jpg","image/png":"png","image/webp":"webp"}

def quota_config(db):
    row=db.scalar(select(TryOnQuotaSetting).order_by(TryOnQuotaSetting.updated_at.desc()))
    if not row:
        row=TryOnQuotaSetting(daily_limit=9,client_ceiling=9,service_charge=Decimal("0.00"),enabled=True); db.add(row); db.commit(); db.refresh(row)
    return row

@router.get("/consent")
def get_photo_consent(user:User=Depends(current_user),db:Session=Depends(get_db)):
    row=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    return {"ai_photo_processing":bool(row.ai_photo_processing) if row else False,
            "photo_server_storage":bool(row.photo_server_storage) if row else False,
            "policy_version":row.policy_version if row else "2026-12-06-v1",
            "updated_at":row.updated_at if row else None,
            "withdrawn_at":row.withdrawn_at if row else None}

@router.put("/consent")
def update_photo_consent(payload:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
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
def delete_my_tryon_data(user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Revoke photo permissions and delete this customer's retained originals and generated previews."""
    from app.models import UserPrivacyConsent
    now=datetime.now(timezone.utc)
    consent=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    if consent:
        consent.ai_photo_processing=False; consent.photo_server_storage=False
        consent.withdrawn_at=now; consent.updated_at=now; consent.source="privacy_delete_request"
    jobs=db.scalars(select(TryOnJob).where(TryOnJob.shopper_id==user.id)).all()
    upload_root=Path("/app/uploads/tryon").resolve(); result_root=(upload_root/"results").resolve()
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
    customer_images:list[UploadFile]=File(...),
    selected_views:str=Form("[\"front\"]"),
    garment_image:UploadFile|None=File(None),
    idempotency_key:str=Header(...,alias="Idempotency-Key"),
    user:User=Depends(current_user),db:Session=Depends(get_db)
):
    if user.role.code!="customer": raise HTTPException(403,"Only customer accounts can request shopper Virtual Try-On")
    consent=db.scalar(select(UserPrivacyConsent).where(UserPrivacyConsent.user_id==user.id))
    if not consent or not consent.ai_photo_processing:
        raise HTTPException(403,"AI photo-processing consent is required. Please review and accept the photo-processing terms before using Virtual Try-On.")
    existing=db.scalar(select(TryOnJob).where(TryOnJob.idempotency_key==idempotency_key))
    if existing:
        if existing.shopper_id != user.id: raise HTTPException(409,"Idempotency key has already been used")
        return {"job_id":existing.id,"status":existing.status,"reused":True}
    try: views=__import__("json").loads(selected_views)
    except Exception: raise HTTPException(400,"Selected views must be valid JSON")
    allowed_views={"front","back","left","right"}
    if not isinstance(views,list) or not views or len(views)>4 or len(set(views))!=len(views) or any(v not in allowed_views for v in views):
        raise HTTPException(400,"Select one or more valid views: front, back, left and right")
    if len(customer_images)!=len(views): raise HTTPException(400,"Capture one customer photo for each selected view")
    cfg=quota_config(db)
    if not cfg.enabled: raise HTTPException(503,"Virtual Try-On is temporarily unavailable")
    product=None
    if product_id:
        product=db.scalar(select(Product).where(Product.id==product_id,Product.is_published.is_(True),Product.status=="approved",Product.is_archived.is_(False),Product.vto_eligible.is_(True)))
        if not product: raise HTTPException(404,"Product is not available for Virtual Try-On")
    elif not garment_image:
        raise HTTPException(400,"Choose a catalogue product or upload a photo of the physical garment")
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
    today=date.today()
    usage=db.scalar(select(TryOnDailyUsage).where(TryOnDailyUsage.shopper_id==user.id,TryOnDailyUsage.usage_date==today))
    used=usage.successful_count if usage else 0
    pending_jobs=db.scalars(select(TryOnJob).where(TryOnJob.shopper_id==user.id,TryOnJob.quota_date==today,TryOnJob.status.in_(["queued","processing"]))).all()
    pending=sum(len(j.selected_views or ["front"]) for j in pending_jobs)
    remaining=max(0,cfg.daily_limit-used-pending)
    if remaining < len(views):
        for f in saved: f.unlink(missing_ok=True)
        raise HTTPException(429,detail={"message":f"This request needs {len(views)} image credits; only {remaining} remain today","used":used,"pending":pending,"limit":cfg.daily_limit,"remaining":remaining})
    wallet=db.scalar(select(ClientServiceWallet).with_for_update().order_by(ClientServiceWallet.updated_at.desc()))
    charge=Decimal(str(cfg.service_charge))*len(views)
    if not wallet or Decimal(str(wallet.balance))<charge:
        for f in saved: f.unlink(missing_ok=True)
        raise HTTPException(402,"Retailer service credits are insufficient for the selected views. Please contact the store.")
    first_path=uploads[views[0]]
    job=TryOnJob(shopper_id=user.id,product_id=product.id if product else None,status="queued",idempotency_key=idempotency_key,
        customer_image_path=first_path,customer_images=uploads,garment_image_path=garment_path,selected_views=views,
        photo_storage_consent=bool(consent.photo_server_storage),charge_amount=charge,quota_date=today)
    db.add(job); db.commit(); db.refresh(job)
    try:
        q=Queue("tryon",connection=Redis.from_url(settings.VALKEY_URL))
        q.enqueue("app.services.tryon_worker.process_tryon",job.id,job_timeout=600,result_ttl=86400,failure_ttl=604800)
    except Exception:
        job.status="failed"; job.error_message="Queue unavailable"; job.completed_at=datetime.now(timezone.utc); db.commit()
        if not consent.photo_server_storage:
            for f in saved: f.unlink(missing_ok=True)
        raise HTTPException(503,"Try-On queue is unavailable; no quota or service credits were consumed")
    return {"job_id":job.id,"status":job.status,"selected_views":views,"reserved_image_credits":len(views),"used":used,"pending":pending+1,"limit":cfg.daily_limit,"remaining":max(0,cfg.daily_limit-used-pending-len(views))}

@router.get("/jobs/{job_id}")
def job_status(job_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or (job.shopper_id!=user.id and user.role.code not in ("admin","super_admin")): raise HTTPException(404,"Job not found")
    urls={v:f"/api/v1/tryon/jobs/{job.id}/results/{v}" for v in (job.result_images or {})}
    if not urls and job.result_image_path: urls={"front":f"/api/v1/tryon/jobs/{job.id}/result"}
    return {"job_id":job.id,"status":job.status,"selected_views":job.selected_views or ["front"],"result_urls":urls,
            "result_url":next(iter(urls.values()),None),"error":job.error_message,"created_at":job.created_at,"completed_at":job.completed_at}

@router.get("/jobs/{job_id}/results/{view}")
def job_view_result(job_id:str,view:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or (job.shopper_id!=user.id and user.role.code not in ("admin","super_admin")): raise HTTPException(404,"Job not found")
    path=(job.result_images or {}).get(view)
    if not path: raise HTTPException(404,"Try-On view is not available")
    result=Path(path).resolve(); allowed=Path("/app/uploads/tryon/results").resolve()
    if result.parent!=allowed or not result.is_file(): raise HTTPException(404,"Try-On result is not available")
    return FileResponse(result,media_type="image/png",filename=f"tryon-{job.id}-{view}.png")

@router.get("/jobs/{job_id}/result")
def job_result(job_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    job=db.get(TryOnJob,job_id)
    if not job or (job.shopper_id!=user.id and user.role.code not in ("admin","super_admin")): raise HTTPException(404,"Job not found")
    if job.status!="succeeded" or not job.result_image_path: raise HTTPException(404,"Try-On result is not available")
    result=Path(job.result_image_path).resolve(); allowed=Path("/app/uploads/tryon/results").resolve()
    if result.parent!=allowed or not result.is_file(): raise HTTPException(404,"Try-On result is not available")
    return FileResponse(result,media_type="image/png",filename=f"tryon-{job.id}.png")

@router.get("/me/usage")
def my_usage(user:User=Depends(current_user),db:Session=Depends(get_db)):
    cfg=quota_config(db); today=date.today()
    usage=db.scalar(select(TryOnDailyUsage).where(TryOnDailyUsage.shopper_id==user.id,TryOnDailyUsage.usage_date==today))
    used=usage.successful_count if usage else 0
    return {"date":str(today),"daily_limit":cfg.daily_limit,"used":used,"remaining":max(0,cfg.daily_limit-used)}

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
