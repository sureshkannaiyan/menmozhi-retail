from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal
import base64
import logging
from sqlalchemy import select
from sqlalchemy.orm import Session
from openai import OpenAI
from app.core.database import SessionLocal
from app.core.config import settings
from app.models import TryOnJob, Product, ProductImage, TryOnDailyUsage, ClientServiceWallet, ClientCreditTransaction, AICreditWallet, AICreditTransaction
from app.core.storage import UPLOADS_ROOT, TRYON_UPLOADS, TRYON_RESULTS
from app.services.realtime import publish_event
from app.services.tryon_prompts import VIEW_PROMPTS, add_brand_watermark, build_tryon_prompt

logging.basicConfig(level=getattr(logging,settings.LOG_LEVEL.upper(),logging.INFO),format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

def _resolve_upload(value: str) -> Path:
    raw=str(value or "")
    if raw.startswith("/uploads/"):
        path=UPLOADS_ROOT / raw.removeprefix("/uploads/")
    else:
        candidate=Path(raw)
        path=candidate if candidate.is_absolute() else UPLOADS_ROOT / candidate
    path=path.resolve()
    root=UPLOADS_ROOT.resolve()
    if root not in path.parents or not path.is_file():
        raise RuntimeError("An uploaded try-on image is unavailable")
    return path


def _publish_job(job):
    provider = job.provider_usage or {}
    result_urls = {view: f"/tryon/jobs/{job.id}/results/{view}" for view in (job.result_images or {})}
    publish_event(f"tryon:{job.id}", "job_update", {
        "job_id": job.id,
        "status": job.status,
        "selected_views": job.selected_views or ["front"],
        "provider_stage": provider.get("stage", "not_started"),
        "provider_current_view": provider.get("current_view"),
        "provider_completed_views": provider.get("completed_views", []),
        "provider_error": provider.get("error"),
        "result_urls": result_urls,
        "result_url": next(iter(result_urls.values()), None),
        "error": job.error_message,
        "completed_at": job.completed_at,
    })

def process_tryon(job_id:str):
    db:Session=SessionLocal(); job=db.get(TryOnJob,job_id)
    if not job or job.status in ("succeeded","failed"): db.close(); return
    generated=[]
    try:
        job.status="processing"; job.started_at=datetime.now(timezone.utc)
        requested_views=job.selected_views or ["front"]
        job.provider_usage={"stage":"worker_started","requested_views":requested_views,"completed_views":[]}
        db.commit()
        _publish_job(job)
        logger.info("Try-On worker picked up job_id=%s views=%s",job_id,requested_views)
        if not settings.OPENAI_API_KEY: raise RuntimeError("AI provider is not configured")
        product=None
        single_image_physical=not job.product_id and not job.garment_image_path
        is_physical_garment=bool(job.garment_image_path) or single_image_physical
        garment_path=None
        if job.garment_image_path:
            # Backward compatibility for jobs queued by the previous two-photo flow.
            garment_path=_resolve_upload(job.garment_image_path)
        elif job.product_id:
            product=db.get(Product,job.product_id)
            if not product: raise RuntimeError("Selected catalogue product is unavailable")
            img=db.scalar(select(ProductImage).where(ProductImage.product_id==product.id).order_by(ProductImage.is_primary.desc(),ProductImage.sort_order))
            if not img: raise RuntimeError("Product has no image configured for Virtual Try-On")
            garment_path=_resolve_upload(img.image_url)
            logger.info(
                "Loaded catalogue VTO reference job_id=%s product_id=%s product_name=%s image_path=%s",
                job_id, product.id, product.name, garment_path.name
            )
        customer_images=job.customer_images or {"front":job.customer_image_path}
        views=job.selected_views or list(customer_images.keys()) or ["front"]
        if len(views)!=len(customer_images): raise RuntimeError("Customer capture is missing for one or more selected views")
        client=OpenAI(api_key=settings.OPENAI_API_KEY,timeout=settings.OPENAI_TIMEOUT_SECONDS,max_retries=settings.OPENAI_MAX_RETRIES)
        out=TRYON_RESULTS; out.mkdir(parents=True,exist_ok=True)
        result_map={}
        for view in views:
            if view not in VIEW_PROMPTS or view not in customer_images: raise RuntimeError(f"Missing {view} customer capture")
            person_path=_resolve_upload(customer_images[view])
            job.provider_usage={"stage":"request_started","requested_views":views,"completed_views":[v for v in views if v in result_map],"current_view":view,"request_started_at":datetime.now(timezone.utc).isoformat()}
            db.commit()
            _publish_job(job)
            logger.info("Submitting OpenAI image edit job_id=%s view=%s model=%s",job_id,view,settings.OPENAI_IMAGE_MODEL)
            if single_image_physical:
                # The customer photo also contains the held garment. Send this image once;
                # the prompt tells the model to identify and apply the visible item in-frame.
                with open(person_path,"rb") as person:
                    result=client.images.edit(
                        model=settings.OPENAI_IMAGE_MODEL,
                        image=person,
                        prompt=build_tryon_prompt(
                            view,
                            is_physical_garment=True,
                            physical_garment_in_same_image=True,
                        ),
                        size="1024x1024",
                        quality="high",
                    )
            else:
                with open(person_path,"rb") as person, open(garment_path,"rb") as garment:
                    result=client.images.edit(
                        model=settings.OPENAI_IMAGE_MODEL,
                        # Catalogue and historical physical jobs retain their two-image input.
                        image=[person,garment],
                        prompt=build_tryon_prompt(
                            view,
                            product=product if not is_physical_garment else None,
                            is_physical_garment=is_physical_garment,
                        ),
                        size="1024x1024",
                        quality="high",
                    )
            logger.info("OpenAI image edit response received job_id=%s view=%s",job_id,view)
            item=result.data[0]
            if not item.b64_json: raise RuntimeError(f"Image provider returned no {view} view")
            raw=base64.b64decode(item.b64_json)
            raw=add_brand_watermark(raw)
            completed_views=[v for v in views if v in result_map]+[view]
            job.provider_usage={"stage":"response_received","requested_views":views,"completed_views":completed_views,"current_view":view,"response_received_at":datetime.now(timezone.utc).isoformat()}
            db.commit()
            _publish_job(job)
            db.refresh(job)
            if job.status!="processing": raise RuntimeError("Try-On cancelled because customer withdrew photo-processing consent")
            output=out/f"{job.id}-{view}.png"; output.write_bytes(raw); generated.append(output); result_map[view]=str(output)
            job.provider_usage={"stage":"saving_results","requested_views":views,"completed_views":list(result_map.keys()),"current_view":view}
            db.commit()
            _publish_job(job)
        charge=Decimal(str(job.charge_amount or 0))
        wallet=None
        if charge > 0:
            wallet=db.scalar(select(ClientServiceWallet).with_for_update().order_by(ClientServiceWallet.updated_at.desc()))
            if not wallet or Decimal(str(wallet.balance))<charge:
                raise RuntimeError("Retailer service-credit balance is insufficient at settlement")
            wallet.balance=Decimal(str(wallet.balance))-charge
        usage=db.scalar(select(TryOnDailyUsage).where(TryOnDailyUsage.shopper_id==job.shopper_id,TryOnDailyUsage.usage_date==job.quota_date).with_for_update())
        if not usage: usage=TryOnDailyUsage(shopper_id=job.shopper_id,usage_date=job.quota_date,successful_count=0); db.add(usage); db.flush()
        included_views=max(0,len(views)-int(job.credit_units or 0))
        usage.successful_count+=included_views
        if charge > 0 and wallet:
            db.add(ClientCreditTransaction(wallet_id=wallet.id,amount=-charge,balance_after=wallet.balance,kind="tryon_success",reference=job.id,description=f"Successful Virtual Try-On: {len(views)} view(s)"))
        job.result_images=result_map; job.result_image_path=result_map.get("front") or next(iter(result_map.values()))
        job.status="succeeded"; job.completed_at=datetime.now(timezone.utc); job.provider_usage={"stage":"completed","provider":"openai","model":settings.OPENAI_IMAGE_MODEL,"views":views,"requested_views":views,"completed_views":views,"image_count":len(views),"input_image_count":int(job.input_image_count or len(views)),"output_image_count":int(job.output_image_count or len(views))}
        db.commit()
        _publish_job(job)
    except Exception as exc:
        logger.exception("Virtual Try-On generation failed job_id=%s",job_id)
        db.rollback()
        for f in generated: f.unlink(missing_ok=True)
        job=db.get(TryOnJob,job_id)
        if job:
            job.status="failed"; job.error_message=str(exc)[:500]; job.completed_at=datetime.now(timezone.utc)
            previous_provider=job.provider_usage or {}
            job.provider_usage={**previous_provider,"stage":"failed","error":str(exc)[:500]}
            reserved=db.scalar(select(AICreditTransaction).where(AICreditTransaction.reference==job.id,AICreditTransaction.kind=="tryon_reservation"))
            refunded=db.scalar(select(AICreditTransaction).where(AICreditTransaction.reference==job.id,AICreditTransaction.kind=="tryon_refund"))
            purchased_reserved=db.scalar(select(AICreditTransaction).where(AICreditTransaction.reference==job.id,AICreditTransaction.kind=="tryon_purchased_reservation"))
            purchased_refunded=db.scalar(select(AICreditTransaction).where(AICreditTransaction.reference==job.id,AICreditTransaction.kind=="tryon_purchased_refund"))
            if (reserved and not refunded and int(job.legacy_credit_units or 0)>0) or (purchased_reserved and not purchased_refunded and (int(job.purchased_input_units or 0)>0 or int(job.purchased_output_units or 0)>0)):
                wallet=db.scalar(select(AICreditWallet).where(AICreditWallet.owner_user_id==job.shopper_id).with_for_update())
                if wallet:
                    legacy_refund=Decimal(int(job.legacy_credit_units or 0)) if reserved and not refunded else Decimal("0")
                    if legacy_refund>0:
                        wallet.balance=Decimal(str(wallet.balance))+legacy_refund
                        db.add(AICreditTransaction(wallet_id=wallet.id,actor_user_id=job.shopper_id,amount=legacy_refund,balance_after=wallet.balance,kind="tryon_refund",reference=job.id,description="Refund legacy assigned credits for failed Virtual Try-On job"))
                    if purchased_reserved and not purchased_refunded:
                        input_refund=int(job.purchased_input_units or 0)
                        output_refund=int(job.purchased_output_units or 0)
                        wallet.input_images_balance=int(wallet.input_images_balance or 0)+input_refund
                        wallet.output_images_balance=int(wallet.output_images_balance or 0)+output_refund
                        db.add(AICreditTransaction(wallet_id=wallet.id,actor_user_id=job.shopper_id,amount=Decimal(output_refund),balance_after=wallet.balance,kind="tryon_purchased_refund",reference=job.id,description=f"Refund failed job: {input_refund} input and {output_refund} output image credits"))
            db.commit()
            _publish_job(job)
    finally:
        try:
            current=db.get(TryOnJob,job_id)
            if current and not current.photo_storage_consent:
                upload_root=TRYON_UPLOADS.resolve()
                source_paths=set([current.customer_image_path] + list((current.customer_images or {}).values()))
                if current.garment_image_path: source_paths.add(current.garment_image_path)
                for source_name in source_paths:
                    try:
                        source=Path(source_name).resolve()
                        if source.parent==upload_root and source.is_file(): source.unlink(missing_ok=True)
                    except Exception: pass
        except Exception: pass
        db.close()
