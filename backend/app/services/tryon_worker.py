from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal
import base64
import logging
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session
from openai import OpenAI
from app.core.database import SessionLocal
from app.core.config import settings
from app.models import TryOnJob, Product, ProductImage, TryOnDailyUsage, ClientServiceWallet, ClientCreditTransaction, AICreditWallet, AICreditTransaction
from app.core.storage import UPLOADS_ROOT, TRYON_UPLOADS, TRYON_RESULTS
from app.services.realtime import publish_event

logging.basicConfig(level=getattr(logging,settings.LOG_LEVEL.upper(),logging.INFO),format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

VIEW_PROMPTS = {
    "front": "Show the customer from the FRONT, preserving the front-facing camera pose and applying the garment naturally.",
    "back": "Show the customer from the BACK. Use the supplied back-facing customer photo as the pose and body reference. Apply the garment's back design faithfully.",
    "left": "Show the customer from the LEFT SIDE. Use the supplied left-profile customer photo as the pose and body reference. Apply the garment naturally.",
    "right": "Show the customer from the RIGHT SIDE. Use the supplied right-profile customer photo as the pose and body reference. Apply the garment naturally.",
}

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

def build_tryon_prompt(view:str, product=None, is_physical_garment:bool=False) -> str:
    """Make the image roles explicit: edit the customer photo using the selected product as reference."""
    view_instruction = VIEW_PROMPTS.get(view)
    if not view_instruction:
        raise ValueError(f"Unsupported try-on view: {view}")
    product_name = str(getattr(product, "name", "") or "").strip()
    product_brand = str(getattr(product, "brand", "") or "").strip()
    product_description = str(getattr(product, "description", "") or "").strip()
    product_details = []
    if product_name:
        product_details.append(f"Selected catalogue item: {product_name}.")
    if product_brand:
        product_details.append(f"Item brand: {product_brand}.")
    if product_description:
        product_details.append(f"Item description: {product_description[:1200]}.")
    context = " ".join(product_details)
    garment_source = (
        "Image 2 is a physical-garment reference photograph. Identify the actual garment in it; ignore hands, people, hangers, packaging and background. "
        if is_physical_garment else
        "Image 2 is the exact selected catalogue product reference. Match its visible colour, pattern, material, cut, embellishments and silhouette. "
    )
    return (
        "Create one photorealistic retail virtual try-on EDIT. IMAGE 1 is the customer's original photograph and is the required base canvas. "
        "IMAGE 2 is the selected item reference and is not the person to reproduce. "
        + garment_source
        + "You MUST visibly apply the item from IMAGE 2 to the person in IMAGE 1. Replace or add the corresponding clothing, jewellery or accessory on the customer, positioned naturally on the correct body area. "
        "The result must be a transformed version of IMAGE 1 with the selected item clearly visible; NEVER return IMAGE 1 unchanged, and never substitute a generic item. "
        "Preserve the customer's face, identity, skin tone, hair, body proportions, pose, camera angle and background. Keep the original person recognisably the same. "
        + view_instruction + " "
        + context
        + " Use only design details visible in the product reference; do not invent hidden patterns or logos. "
        "Make the item realistically fitted and scaled to the person. Do not add unrelated accessories, captions, watermarks or extra text."
    )


def add_brand_watermark(image_bytes:bytes) -> bytes:
    """Add a subtle Menmozhi wordmark in a bottom band after image generation."""
    image = Image.open(BytesIO(image_bytes)).convert("RGBA")
    width, height = image.size
    font_size = max(16, int(width * 0.022))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", font_size)
    except OSError:
        font = ImageFont.load_default()
    label = "MENMOZHI TECHNOLOGIES"
    text_box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), label, font=font)
    text_width = text_box[2] - text_box[0]
    text_height = text_box[3] - text_box[1]
    pad_x = max(12, int(width * 0.018))
    pad_y = max(8, int(width * 0.012))
    band_width = min(width - 16, text_width + pad_x * 2)
    band_height = text_height + pad_y * 2
    left = max(8, (width - band_width) // 2)
    top = max(8, height - band_height - max(10, int(height * 0.018)))
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        (left, top, left + band_width, top + band_height),
        radius=max(8, int(width * 0.012)),
        fill=(13, 38, 68, 150),
        outline=(255, 255, 255, 85),
        width=max(1, width // 900),
    )
    draw.text(
        (left + (band_width - text_width) // 2 - text_box[0], top + pad_y - text_box[1]),
        label,
        font=font,
        fill=(255, 255, 255, 245),
    )
    result = Image.alpha_composite(image, overlay).convert("RGB")
    buffer = BytesIO()
    result.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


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
        is_physical_garment=bool(job.garment_image_path)
        if is_physical_garment:
            garment_path=_resolve_upload(job.garment_image_path)
        else:
            product=db.get(Product,job.product_id) if job.product_id else None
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
            with open(person_path,"rb") as person, open(garment_path,"rb") as garment:
                result=client.images.edit(
                    model=settings.OPENAI_IMAGE_MODEL,
                    # Keep the customer first: it is the image to transform. The chosen product is
                    # second and serves only as the garment/accessory reference.
                    image=[person,garment],
                    prompt=build_tryon_prompt(view, product=product if not is_physical_garment else None,
                                              is_physical_garment=is_physical_garment),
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
        job.status="succeeded"; job.completed_at=datetime.now(timezone.utc); job.provider_usage={"stage":"completed","provider":"openai","model":settings.OPENAI_IMAGE_MODEL,"views":views,"requested_views":views,"completed_views":views,"image_count":len(views)}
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
            if reserved and not refunded and int(job.credit_units or 0)>0:
                wallet=db.scalar(select(AICreditWallet).where(AICreditWallet.owner_user_id==job.shopper_id).with_for_update())
                if wallet:
                    refund=Decimal(int(job.credit_units)); wallet.balance=Decimal(str(wallet.balance))+refund
                    db.add(AICreditTransaction(wallet_id=wallet.id,actor_user_id=job.shopper_id,amount=refund,balance_after=wallet.balance,kind="tryon_refund",reference=job.id,description="Refund for failed Virtual Try-On job"))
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
