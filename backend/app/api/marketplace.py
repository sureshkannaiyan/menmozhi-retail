from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import re, uuid, secrets, hashlib, hmac, requests
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Header
from pydantic import BaseModel, Field
from sqlalchemy import select, or_, and_, func
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models import User, Tenant, Category, Product, CommerceActivityEvent
from app.models.services import ServiceListing, ServiceBooking
from app.models.service_reviews import ServiceReview
from app.api.deps import current_user, optional_current_user, has_permission
from app.services.tenancy import tenant_for_user, resolve_public_tenant, tenant_setting, save_tenant_setting
from app.core.storage import PRODUCT_UPLOADS
from app.services.service_booking_notifications import notify_service_booking
from app.services.listing_analytics import record_listing_view
from app.services.payment_accounts import menmozhi_credentials

router=APIRouter(prefix="/marketplace",tags=["marketplace"])

CATALOGUE = {
"products": {
"Clothing & Fashion":["Men's clothing","Women's clothing","Kids' clothing","Ethnic wear","Western wear","Footwear","Bags & accessories"],
"Jewellery & Watches":["Gold jewellery","Silver jewellery","Diamond jewellery","Imitation jewellery","Gemstones","Watches"],
"Beauty & Personal Care":["Skincare","Makeup","Haircare","Fragrances","Personal care"],
"Electronics":["Mobiles","Computers & laptops","Accessories","Home appliances","Cameras"],
"Furniture":["Sofas","Beds","Dining tables","Chairs","Storage","Office furniture"],
"Building Materials":["Plywood","Doors","Windows","Laminates","Tiles","Sanitaryware","Paints","Hardware"],
"Home & Interiors":["Lighting","Home decor","Curtains","Mattresses","Modular kitchens","Wardrobes"],
"Food & Grocery":["Groceries","Fruits & vegetables","Bakery","Snacks","Packaged foods","Beverages"],
"Sports & Fitness":["Sportswear","Fitness equipment","Outdoor equipment"],
"Automotive":["Car parts","Bike parts","Tyres","Accessories","Tools"],
"Books & Stationery":["Books","School supplies","Office stationery"],
"Healthcare Products":["Medical equipment","Wellness products","Mobility aids"],
"Baby & Kids":["Toys","Baby care","Kids accessories"],
"Pets":["Pet food","Pet accessories","Pet care products"]
},
"services": {
"Home Services":["Carpentry","Plumbing","Electrical work","Painting","Cleaning","Pest control","Appliance repair","AC service"],
"Construction & Renovation":["Civil works","Masonry","Roofing","Waterproofing","Renovation","Building contractors"],
"Interiors & Home Design":["Interior design","Architectural design","Modular kitchen design","Wardrobe design","3D home visualisation","Furniture planning"],
"Beauty & Wellness":["Beauty salon","Hair styling","Makeup artist","Bridal makeup","Spa","Massage","Nail care"],
"Travel & Transport":["Travel agents","Tour packages","Cab booking","Airport transfers","Vehicle rental","Guided tours"],
"Hotels & Hospitality":["Hotels","Resorts","Homestays","Serviced apartments","Banquet halls","Event venues"],
"Food Services":["Restaurants","Catering","Cloud kitchens","Bakery orders","Tiffin services","Food delivery"],
"Software & IT":["Software development","Website development","Mobile apps","IT consulting","Cloud services","Cybersecurity","Technical support"],
"Healthcare":["Doctors","Clinics","Dental care","Diagnostics","Physiotherapy","Teleconsultation","Home nursing"],
"Insurance & Finance":["Life insurance","Health insurance","Vehicle insurance","Business insurance","Financial planning","Tax consulting"],
"Education & Training":["Home tutors","Coaching centres","Online courses","Skill training","Language training"],
"Professional Services":["Legal services","Accounting","Auditing","Business consulting","HR services","Digital marketing"],
"Events & Media":["Event planning","Photography","Videography","Decorators","DJ & entertainment"],
"Automotive Services":["Car repair","Bike repair","Vehicle servicing","Car wash","Roadside assistance"],
"Logistics & Moving":["Packers & movers","Courier","Freight","Local delivery","Storage"],
"Agriculture":["Farm equipment rental","Agronomy consulting","Irrigation services","Landscaping"]
}}

class ServiceIn(BaseModel):
    name: str = Field(min_length=2,max_length=220)
    category_id: str | None = None
    description: str | None = None
    service_type: str = Field(default="appointment",pattern="^(appointment|request|on_demand|reservation)$")
    pricing_mode: str = Field(default="fixed",pattern="^(fixed|hourly|starting_at|quote)$")
    price: Decimal | None = Field(default=None,ge=0)
    offer_price: Decimal | None = Field(default=None,ge=0)
    offer_enabled: bool = False
    offer_starts_at: datetime | None = None
    offer_ends_at: datetime | None = None
    currency: str = Field(default="INR",min_length=3,max_length=3)
    duration_minutes: int | None = Field(default=None,ge=5,le=1440)
    location_mode: str = Field(default="at_provider",pattern="^(at_provider|customer_location|online|flexible)$")
    location_text: str | None = None
    contact_phone: str | None = None
    images: list[str] = Field(default_factory=list)
    availability: dict = Field(default_factory=dict)
    booking_enabled: bool = True
    vto_eligible: bool = False
    status: str = Field(default="draft",pattern="^(draft|published|paused)$")

class BookingIn(BaseModel):
    starts_at: datetime
    customer_note: str | None = Field(default=None, max_length=2000)
    service_address: str = Field(min_length=5, max_length=2000)
    guest_name: str | None = Field(default=None, max_length=160)
    guest_email: str | None = Field(default=None, max_length=254)
    guest_phone: str | None = Field(default=None, max_length=30)

def slugify(value):
    return re.sub(r"[^a-z0-9]+","-",value.lower()).strip("-")[:220] or "service"

def tenant_scope(db,user,tenant_slug=None,retailer_email=None):
    if user.role.code=="super_admin":
        if retailer_email:
            owner=db.scalar(select(User).where(func.lower(User.email)==retailer_email.strip().lower()))
            tenant=db.scalar(select(Tenant).where(Tenant.owner_user_id==owner.id)) if owner else None
            if not owner or not tenant: raise HTTPException(404,"No retailer tenant was found for that email address.")
            if tenant.status!="active" or not tenant.account_enabled or tenant.deleted_at: raise HTTPException(409,"This retailer account is not active.")
            return tenant
        if not tenant_slug: raise HTTPException(400,"Select a retailer tenant.")
        tenant=db.scalar(select(Tenant).where(Tenant.slug==tenant_slug.lower()))
        if not tenant: raise HTTPException(404,"Tenant not found.")
        return tenant
    if retailer_email: raise HTTPException(403,"Only Super Admin can assign catalogue items by retailer email.")
    return tenant_for_user(db,user)

def can_manage(db,user):
    return user.role.code in ("admin","super_admin") or has_permission(db,user,"service.manage")


INTERIOR_PREVIEW_CATEGORY_TERMS = (
    "interior", "home design", "home-design", "modular kitchen",
    "wardrobe design", "furniture planning", "3d home", "3d visual",
    "room design", "living room", "bedroom design", "kitchen design",
    "space planning", "interior design",
)


def service_category_supports_preview(db, category_id, tenant_id):
    if not category_id:
        return False
    category = db.get(Category, category_id)
    if not category or category.tenant_id not in (None, tenant_id):
        return False
    if getattr(category, "listing_type", "products") != "services":
        return False
    name = str(category.name or "").strip().lower()
    return any(term in name for term in INTERIOR_PREVIEW_CATEGORY_TERMS)

def service_offer_active(row, now=None):
    now = now or datetime.now(timezone.utc)
    if not row.offer_enabled or row.offer_price is None or row.price is None:
        return False
    if row.offer_price >= row.price:
        return False
    starts_at = row.offer_starts_at
    ends_at = row.offer_ends_at
    if starts_at and starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    if ends_at and ends_at.tzinfo is None:
        ends_at = ends_at.replace(tzinfo=timezone.utc)
    if starts_at and starts_at > now:
        return False
    if ends_at and ends_at < now:
        return False
    return True

def validate_service_offer(data):
    if data.offer_enabled:
        if data.price is None or data.offer_price is None:
            raise HTTPException(422, "Set both the regular service price and offer price.")
        if data.offer_price >= data.price:
            raise HTTPException(422, "Offer price must be lower than the regular price.")
    for field in (data.offer_starts_at, data.offer_ends_at):
        if field is not None and field.tzinfo is None:
            raise HTTPException(422, "Offer dates must include a timezone.")
    if data.offer_starts_at and data.offer_ends_at and data.offer_ends_at <= data.offer_starts_at:
        raise HTTPException(422, "Offer end time must be after the start time.")

def service_pricing(row, db=None):
    now = datetime.now(timezone.utc)
    if service_offer_active(row, now):
        return {"price": row.offer_price, "original_price": row.price, "offer_price": row.offer_price,
                "offer_active": True, "offer_source": "service"}
    defaults = tenant_setting(db, row.tenant_id, "service_offer_defaults", {}) if db else {}
    defaults = defaults if isinstance(defaults, dict) else {}
    pct = defaults.get("discount_percentage")
    enabled = bool(defaults.get("enabled"))
    starts = defaults.get("starts_at")
    ends = defaults.get("ends_at")
    try:
        starts_dt = datetime.fromisoformat(starts.replace("Z", "+00:00")) if starts else None
        ends_dt = datetime.fromisoformat(ends.replace("Z", "+00:00")) if ends else None
        if starts_dt and starts_dt.tzinfo is None: starts_dt = starts_dt.replace(tzinfo=timezone.utc)
        if ends_dt and ends_dt.tzinfo is None: ends_dt = ends_dt.replace(tzinfo=timezone.utc)
        pct = Decimal(str(pct))
        if not (Decimal("0.01") <= pct <= Decimal("90")): raise ValueError()
    except Exception:
        enabled = False
        pct = Decimal("0")
        starts_dt = ends_dt = None
    active = enabled and row.price is not None and row.price > 0 and (not starts_dt or starts_dt <= now) and (not ends_dt or ends_dt >= now)
    if active:
        effective = (row.price * (Decimal("100") - pct) / Decimal("100")).quantize(Decimal("0.01"))
        if effective > 0 and effective < row.price:
            return {"price": effective, "original_price": row.price, "offer_price": effective,
                    "offer_active": True, "offer_source": "store"}
    return {"price": row.price, "original_price": row.price, "offer_price": row.offer_price,
            "offer_active": False, "offer_source": None}


def service_out(row, db=None):
    pricing = service_pricing(row, db)
    price = pricing["price"]
    original = pricing["original_price"]
    offer = pricing["offer_price"]
    active = pricing["offer_active"]
    return {"id":row.id,"tenant_id":row.tenant_id,"category_id":row.category_id,"name":row.name,"slug":row.slug,
      "description":row.description,"service_type":row.service_type,"pricing_mode":row.pricing_mode,
      "price":str(price) if price is not None else None,
      "original_price":str(original) if original is not None else None,
      "offer_price":str(offer) if offer is not None else None,"offer_enabled":row.offer_enabled,
      "offer_active":active,"offer_source":pricing["offer_source"],
      "offer_starts_at":row.offer_starts_at.isoformat() if row.offer_starts_at else None,
      "offer_ends_at":row.offer_ends_at.isoformat() if row.offer_ends_at else None,
      "offer_percentage":round((float(original)-float(price))*100/float(original)) if active and float(original or 0)>0 else 0,
      "currency":row.currency,"duration_minutes":row.duration_minutes,"location_mode":row.location_mode,"location_text":row.location_text,
      "contact_phone":row.contact_phone,"images":row.images or [],"availability":row.availability or {},
      "booking_enabled":row.booking_enabled,"vto_eligible":row.vto_eligible,"status":row.status,
      "share_path":f"/services/{row.tenant_id}/{row.slug}"}

@router.post("/services/images/upload")
async def upload_service_image(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Optimise and store a service gallery image for an authorised service manager."""
    if user.role.code not in ("admin", "super_admin") and not has_permission(db, user, "service.manage"):
        raise HTTPException(403, "Missing permission: service.manage")
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(415, "Only JPG, PNG and WEBP images are allowed")
    from app.services.image_optimizer import optimise_marketplace_image
    original = await file.read()
    optimized, width, height = optimise_marketplace_image(original)
    base = PRODUCT_UPLOADS / "services"
    base.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.webp"
    (base / name).write_bytes(optimized)
    return {"image_url": f"/uploads/products/services/{name}", "filename": name,
            "size": len(optimized), "original_size": len(original),
            "width": width, "height": height, "format": "webp"}

@router.get("/category-catalogue")
def category_catalogue(listing_type:str="products"):
    key="services" if listing_type in ("services","service") else "products"
    return {"listing_type":key,"categories":[{"name":name,"slug":slugify(name),"subcategories":[{"name":sub,"slug":slugify(sub)} for sub in subs]} for name,subs in CATALOGUE[key].items()]}

@router.post("/categories/import")
def import_category(payload:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if not can_manage(db,user): raise HTTPException(403,"Category management permission required.")
    listing_type=payload.get("listing_type","products")
    if listing_type not in ("products","services"): raise HTTPException(400,"Invalid listing type.")
    name=str(payload.get("name") or "").strip()
    slug=slugify(str(payload.get("slug") or name))
    if not name: raise HTTPException(400,"Category name is required.")
    tenant=tenant_scope(db,user,payload.get("tenant_slug"))
    parent_id=None
    parent_name=str(payload.get("parent_name") or "").strip()
    if parent_name:
        parent_slug=slugify(parent_name)
        parent=db.scalar(select(Category).where(Category.tenant_id==tenant.id,Category.slug==parent_slug,Category.listing_type==listing_type))
        if not parent:
            parent=Category(tenant_id=tenant.id,name=parent_name,slug=parent_slug,listing_type=listing_type,is_active=True)
            db.add(parent);db.flush()
        parent_id=parent.id
    existing=db.scalar(select(Category).where(Category.tenant_id==tenant.id,Category.slug==slug,Category.listing_type==listing_type))
    if existing:
        if parent_id and not existing.parent_id:
            existing.parent_id=parent_id
            db.commit()
        return {"id":existing.id,"name":existing.name,"slug":existing.slug,"already_exists":True}
    row=Category(tenant_id=tenant.id,name=name,slug=slug,parent_id=parent_id,description=payload.get("description"),listing_type=listing_type,is_active=True)
    db.add(row);db.commit();db.refresh(row)
    return {"id":row.id,"name":row.name,"slug":row.slug,"parent_id":row.parent_id,"listing_type":listing_type}


@router.get("/services/offer-defaults")
def get_service_offer_defaults(tenant_slug: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not can_manage(db, user):
        raise HTTPException(403, "Service management permission required.")
    tenant = tenant_scope(db, user, tenant_slug)
    cfg = tenant_setting(db, tenant.id, "service_offer_defaults", {})
    cfg = cfg if isinstance(cfg, dict) else {}
    return {"enabled": bool(cfg.get("enabled", False)),
            "discount_percentage": str(cfg.get("discount_percentage", "10")),
            "starts_at": cfg.get("starts_at"), "ends_at": cfg.get("ends_at")}


@router.put("/services/offer-defaults")
def update_service_offer_defaults(data: dict, tenant_slug: str | None = None,
                                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not can_manage(db, user):
        raise HTTPException(403, "Service management permission required.")
    if set(data) - {"enabled", "discount_percentage", "starts_at", "ends_at"}:
        raise HTTPException(400, "Unsupported store-wide offer setting.")
    enabled = data.get("enabled", False)
    if not isinstance(enabled, bool):
        raise HTTPException(422, "enabled must be true or false.")
    try:
        pct = Decimal(str(data.get("discount_percentage", "10")))
    except Exception:
        raise HTTPException(422, "Enter a valid discount percentage.")
    if pct < Decimal("0.01") or pct > Decimal("90"):
        raise HTTPException(422, "Store-wide discount must be between 0.01% and 90%.")
    parsed = {}
    for key in ("starts_at", "ends_at"):
        raw = data.get(key)
        if raw:
            try:
                dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(422, f"{key} must be a valid ISO date/time.")
            if dt.tzinfo is None:
                raise HTTPException(422, f"{key} must include a timezone.")
            parsed[key] = dt.astimezone(timezone.utc).isoformat()
        else:
            parsed[key] = None
    if parsed["starts_at"] and parsed["ends_at"] and parsed["ends_at"] <= parsed["starts_at"]:
        raise HTTPException(422, "Offer end time must be after the start time.")
    tenant = tenant_scope(db, user, tenant_slug)
    cfg = {"enabled": enabled, "discount_percentage": str(pct),
           "starts_at": parsed["starts_at"], "ends_at": parsed["ends_at"]}
    save_tenant_setting(db, tenant.id, "service_offer_defaults", cfg)
    db.commit()
    return cfg

@router.get("/services")
def manage_services(tenant_slug:str|None=None,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if not can_manage(db,user): raise HTTPException(403,"Service management permission required.")
    tenant=tenant_scope(db,user,tenant_slug)
    rows=db.scalars(select(ServiceListing).where(ServiceListing.tenant_id==tenant.id).order_by(ServiceListing.created_at.desc())).all()
    return {"items":[service_out(x,db) for x in rows],"total":len(rows),"tenant":{"id":tenant.id,"slug":tenant.slug,"name":tenant.display_name}}

@router.post("/services")
def create_service(data:ServiceIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db),tenant_slug:str|None=None,retailer_email:str|None=None):
    if not can_manage(db,user): raise HTTPException(403,"Service management permission required.")
    tenant=tenant_scope(db,user,tenant_slug,retailer_email)
    validate_service_offer(data)
    if data.category_id:
        cat=db.get(Category,data.category_id)
        if not cat or cat.tenant_id not in (None,tenant.id) or getattr(cat,"listing_type","products")!="services":
            raise HTTPException(400,"Choose a service category belonging to this tenant.")
    base=slugify(data.name); slug=base; n=2
    while db.scalar(select(ServiceListing.id).where(ServiceListing.tenant_id==tenant.id,ServiceListing.slug==slug)):
        suffix=f"-{n}";slug=base[:220-len(suffix)]+suffix;n+=1
    eligible = bool(data.vto_eligible and service_category_supports_preview(db, data.category_id, tenant.id))
    row=ServiceListing(tenant_id=tenant.id,provider_user_id=tenant.owner_user_id if user.role.code=="super_admin" else user.id,slug=slug,**{**data.model_dump(),"vto_eligible":eligible})
    db.add(row);db.commit();db.refresh(row)
    return service_out(row,db)

@router.patch("/services/{service_id}")
def update_service(service_id:str,data:ServiceIn,user:User=Depends(current_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
    if not can_manage(db,user): raise HTTPException(403,"Service management permission required.")
    tenant=tenant_scope(db,user,tenant_slug)
    validate_service_offer(data)
    row=db.get(ServiceListing,service_id)
    if not row or row.tenant_id!=tenant.id: raise HTTPException(404,"Service not found.")
    if data.category_id:
        cat=db.get(Category,data.category_id)
        if not cat or cat.tenant_id not in (None,row.tenant_id) or getattr(cat,"listing_type","products")!="services":
            raise HTTPException(400,"Choose a service category belonging to this tenant.")
    for key,value in data.model_dump().items(): setattr(row,key,value)
    row.vto_eligible = bool(data.vto_eligible and service_category_supports_preview(db, data.category_id, tenant.id))
    db.commit();db.refresh(row);return service_out(row,db)

@router.get("/storefront/services")
def public_services(request:Request,tenant_slug:str|None=None,q:str|None=None,category_id:str|None=None,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db)):
    tenant=resolve_public_tenant(db,tenant_slug,request.headers.get("host"))
    query=select(ServiceListing).where(ServiceListing.tenant_id==tenant.id,ServiceListing.status=="published")
    if category_id: query=query.where(ServiceListing.category_id==category_id)
    if q: query=query.where(ServiceListing.name.ilike(f"%{q.strip()}%"))
    rows=db.scalars(query.order_by(ServiceListing.created_at.desc())).all()
    return {"tenant":{"slug":tenant.slug,"name":tenant.display_name},"items":[service_out(x,db) for x in rows]}

@router.get("/storefront/services/{service_slug}")
def public_service(service_slug:str,request:Request,tenant_slug:str|None=None,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db)):
    tenant=resolve_public_tenant(db,tenant_slug,request.headers.get("host"))
    row=db.scalar(select(ServiceListing).where(ServiceListing.tenant_id==tenant.id,ServiceListing.slug==service_slug,ServiceListing.status=="published"))
    if not row: raise HTTPException(404,"Service not found.")
    record_listing_view(db, request, user, tenant, "service", row.id, row.name, currency=row.currency or "INR")
    result = service_out(row, db)
    profile = tenant_setting(db, tenant.id, "business_profile", {})
    branding = tenant_setting(db, tenant.id, "business_branding", {})
    profile = profile if isinstance(profile, dict) else {}
    branding = branding if isinstance(branding, dict) else {}
    result["provider"] = {
        "tenant_slug": tenant.slug, "display_name": profile.get("display_name") or tenant.display_name,
        "legal_name": profile.get("legal_name") or "", "tagline": profile.get("tagline") or "",
        "description": profile.get("description") or profile.get("about") or "",
        "email": profile.get("email") or "", "phone": profile.get("phone") or row.contact_phone or "",
        "website": profile.get("website") or "", "logo_url": branding.get("logo_url"),
        "cover_image_url": branding.get("cover_image_url") or profile.get("cover_image_url"),
        "address": profile.get("address") or profile.get("address_line1") or "",
        "city": profile.get("city") or "", "state": profile.get("state") or "",
        "pincode": profile.get("pincode") or profile.get("postal_code") or "",
    }
    return result

@router.post("/storefront/services/{service_id}/book")
def book_service(service_id:str,data:BookingIn,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db)):
    if user and user.role.code!="customer": raise HTTPException(403,"Use a customer account to book a service.")
    if not str(data.service_address or "").strip(): raise HTTPException(400,"Enter the address where the service will be delivered.")
    guest_token=None
    if not user:
        name=str(data.guest_name or "").strip()
        email=str(data.guest_email or "").strip().lower()
        phone=str(data.guest_phone or "").strip()
        if len(name)<2 or not email or "@" not in email or len(email)>254 or len(phone)<7:
            raise HTTPException(400,"Enter your name, valid email address and mobile number to book this service.")
        guest_token=secrets.token_urlsafe(32)
    row=db.scalar(select(ServiceListing).where(ServiceListing.id==service_id).with_for_update())
    if not row or row.status!="published" or not row.booking_enabled: raise HTTPException(404,"This service is not available for booking.")
    start=data.starts_at
    if start.tzinfo is None: raise HTTPException(400,"Booking time must include a timezone.")
    start=start.astimezone(timezone.utc)
    if start<datetime.now(timezone.utc)-timedelta(minutes=1): raise HTTPException(400,"Choose a future booking time.")
    end=start+timedelta(minutes=row.duration_minutes or 60)
    availability=row.availability or {}
    try: local_start=start.astimezone(ZoneInfo(str(availability.get("timezone") or "Asia/Kolkata")))
    except Exception: raise HTTPException(400,"Service availability has an invalid timezone.")
    allowed_days=availability.get("days")
    if isinstance(allowed_days,list) and local_start.isoweekday() not in allowed_days: raise HTTPException(400,"This service is not available on the selected day.")
    local_clock=local_start.strftime("%H:%M")
    if not str(availability.get("start") or "00:00")<=local_clock<str(availability.get("end") or "23:59"): raise HTTPException(400,"Choose a time within the provider's available hours.")
    overlap=db.scalar(select(ServiceBooking.id).where(ServiceBooking.service_id==row.id,ServiceBooking.status.in_(("requested","confirmed")),ServiceBooking.starts_at<end,ServiceBooking.ends_at>start).limit(1))
    if overlap: raise HTTPException(409,"That time is no longer available. Please choose another time.")
    booking=ServiceBooking(booking_number="SB-"+uuid.uuid4().hex[:10].upper(),tenant_id=row.tenant_id,service_id=row.id,customer_id=user.id if user else None,guest_name=str(data.guest_name or "").strip() if not user else None,guest_email=str(data.guest_email or "").strip().lower() if not user else None,guest_phone=str(data.guest_phone or "").strip() if not user else None,guest_access_token_hash=hashlib.sha256(guest_token.encode()).hexdigest() if guest_token else None,guest_access_expires_at=datetime.now(timezone.utc)+timedelta(days=30) if guest_token else None,starts_at=start,ends_at=end,quoted_price=service_pricing(row,db)["price"],currency=row.currency,customer_note=data.customer_note,service_address=data.service_address.strip())
    db.add(booking);db.commit();db.refresh(booking);notify_service_booking(db,booking)
    return {"id":booking.id,"booking_number":booking.booking_number,"status":booking.status,"starts_at":booking.starts_at,"ends_at":booking.ends_at,"service_name":row.name,"guest_access_token":guest_token}


@router.get("/guest/bookings/{booking_id}")
def guest_booking_status(booking_id:str,guest_token:str=Header(...,alias="X-Guest-Access-Token"),db:Session=Depends(get_db)):
    booking=db.scalar(select(ServiceBooking).where(ServiceBooking.id==booking_id,ServiceBooking.customer_id.is_(None)))
    if not booking or not booking.guest_access_token_hash or not booking.guest_access_expires_at: raise HTTPException(404,"Booking not found.")
    expiry=booking.guest_access_expires_at
    if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
    supplied=hashlib.sha256(guest_token.encode()).hexdigest()
    if expiry<=datetime.now(timezone.utc) or not hmac.compare_digest(supplied,booking.guest_access_token_hash): raise HTTPException(404,"Booking not found.")
    service=db.get(ServiceListing,booking.service_id)
    return {"id":booking.id,"booking_number":booking.booking_number,"service_id":booking.service_id,"service_name":service.name if service else "Service","starts_at":booking.starts_at,"ends_at":booking.ends_at,"status":booking.status,"payment_status":booking.payment_status,"quoted_price":str(booking.quoted_price) if booking.quoted_price is not None else None,"currency":booking.currency,"customer_name":booking.guest_name,"service_address":booking.service_address,"customer_note":booking.customer_note}


@router.get("/bookings")
def list_bookings(user:User=Depends(current_user),db:Session=Depends(get_db),tenant_slug:str|None=None):
    if user.role.code=="customer":
        filters=[ServiceBooking.customer_id==user.id]
    else:
        if not can_manage(db,user): raise HTTPException(403,"Booking access denied.")
        tenant=tenant_scope(db,user,tenant_slug)
        filters=[ServiceBooking.tenant_id==tenant.id]
    filters.append(ServiceBooking.status!="deleted")
    rows=db.execute(select(ServiceBooking,ServiceListing,User,ServiceReview).join(ServiceListing,ServiceListing.id==ServiceBooking.service_id).outerjoin(User,User.id==ServiceBooking.customer_id).outerjoin(ServiceReview,ServiceReview.booking_id==ServiceBooking.id).where(*filters).order_by(ServiceBooking.starts_at.desc()).limit(300)).all()
    return {"items":[{"id":b.id,"booking_number":b.booking_number,"service_id":s.id,"service_name":s.name,"customer_name":u.full_name if u else b.guest_name,"customer_email":u.email if u else b.guest_email,"customer_phone":u.phone if u else b.guest_phone,"starts_at":b.starts_at,"ends_at":b.ends_at,"status":b.status,"payment_status":b.payment_status,"quoted_price":str(b.quoted_price) if b.quoted_price is not None else None,"currency":b.currency,"customer_note":b.customer_note,"service_address":b.service_address,"review":({"id":review.id,"rating":review.rating,"comment":review.comment,"is_visible":review.is_visible,"is_reported":review.is_reported,"created_at":review.created_at.isoformat()} if review else None)} for b,s,u,review in rows]}

@router.patch("/bookings/{booking_id}")
def update_booking(booking_id:str,payload:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if not can_manage(db,user): raise HTTPException(403,"Booking management permission required.")
    is_super=user.role.code=="super_admin"
    tenant=tenant_for_user(db,user) if not is_super else None
    row=db.get(ServiceBooking,booking_id)
    if not row or row.status=="deleted" or (tenant and row.tenant_id!=tenant.id): raise HTTPException(404,"Booking not found.")
    if not is_super:
        status=str(payload.get("status") or "")
        if status not in ("confirmed","rejected","completed","cancelled"): raise HTTPException(400,"Invalid booking status.")
        row.status=status
    else:
        if "status" in payload:
            status=str(payload["status"] or "")
            if status not in ("requested","confirmed","rejected","completed","cancelled"): raise HTTPException(400,"Invalid booking status.")
            row.status=status
        if "starts_at" in payload:
            try:
                value=datetime.fromisoformat(str(payload["starts_at"]).replace("Z","+00:00"))
                if value.tzinfo is None: value=value.replace(tzinfo=timezone.utc)
                row.starts_at=value
                if row.ends_at and row.ends_at<=value: row.ends_at=None
            except (TypeError,ValueError): raise HTTPException(400,"Invalid booking date and time.")
        if "quoted_price" in payload:
            try:
                price=Decimal(str(payload["quoted_price"])) if payload["quoted_price"] not in (None,"") else None
                if price is not None and price<0: raise ValueError()
                row.quoted_price=price
            except Exception: raise HTTPException(400,"Invalid booking price.")
        if "customer_note" in payload: row.customer_note=str(payload["customer_note"] or "")[:2000] or None
        if "service_address" in payload: row.service_address=str(payload["service_address"] or "")[:2000] or None
    row.updated_at=datetime.now(timezone.utc)
    db.commit()
    return {"id":row.id,"status":row.status,"starts_at":row.starts_at,"quoted_price":str(row.quoted_price) if row.quoted_price is not None else None}

@router.delete("/bookings/{booking_id}")
def delete_booking(booking_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="super_admin": raise HTTPException(403,"Only Super Admin can delete service bookings.")
    row=db.get(ServiceBooking,booking_id)
    if not row or row.status=="deleted": raise HTTPException(404,"Booking not found.")
    # Soft-delete to preserve linked service reviews and the audit trail.
    row.status="deleted"
    row.updated_at=datetime.now(timezone.utc)
    db.commit()
    return {"id":row.id,"deleted":True}

@router.get("/share/{listing_type}/{listing_id}")
def share_listing(listing_type:str,listing_id:str,request:Request,db:Session=Depends(get_db)):
    if listing_type=="service":
        row=db.get(ServiceListing,listing_id)
        if not row or row.status!="published": raise HTTPException(404,"Listing not found.")
        tenant=db.get(Tenant,row.tenant_id)
        path=f"/services/{tenant.slug}/{row.slug}"
        title=row.name
    elif listing_type=="product":
        from app.models.catalog import Product
        row=db.get(Product,listing_id)
        if not row or not row.is_published: raise HTTPException(404,"Listing not found.")
        tenant=db.get(Tenant,row.tenant_id)
        if not tenant: raise HTTPException(404,"Listing not found.")
        path=f"/shop/{tenant.slug}?product_id={row.id}"
        title=row.name
    else: raise HTTPException(400,"Unsupported listing type.")
    host=tenant.custom_domain or request.headers.get("host","").split(":")[0]
    scheme="http" if host.startswith(("localhost","127.0.0.1")) else "https"
    return {"title":title,"url":f"{scheme}://{host}{path}","path":path}


@router.get("/provider/listing-analytics")
def provider_listing_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Tenant-scoped product/service listing visitors. Super Admin is never a provider viewer."""
    if user.role.code == "super_admin" or not can_manage(db, user):
        raise HTTPException(403, "Listing analytics are available to retailer service providers only.")
    tenant = tenant_for_user(db, user)
    start = None
    end = None
    try:
        start = datetime.fromisoformat(start_date).date() if start_date else None
        end = datetime.fromisoformat(end_date).date() if end_date else None
    except ValueError:
        raise HTTPException(400, "Analytics dates must use YYYY-MM-DD.")
    if start and end and start > end:
        raise HTTPException(400, "Start date must not be after end date.")
    query = select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.event_type == "listing_viewed",
    )
    if start:
        query = query.where(func.date(CommerceActivityEvent.created_at) >= start)
    if end:
        query = query.where(func.date(CommerceActivityEvent.created_at) <= end)
    events = db.scalars(query.order_by(CommerceActivityEvent.created_at.desc())).all()
    grouped = {}
    unique_visitors = set()
    for event in events:
        extra = event.extra_data or {}
        kind = extra.get("listing_type")
        listing_id = str(extra.get("listing_id") or "")
        visitor_hash = str(extra.get("visitor_hash") or event.user_id or event.id)
        if kind not in ("product", "service") or not listing_id:
            continue
        key = (kind, listing_id)
        item = grouped.setdefault(key, {
            "listing_type": kind,
            "listing_id": listing_id,
            "listing_name": event.product_name,
            "views": 0,
            "_visitors": set(),
        })
        item["views"] += 1
        item["_visitors"].add(visitor_hash)
        unique_visitors.add(visitor_hash)
    listings = []
    for item in grouped.values():
        item["unique_visitors"] = len(item.pop("_visitors"))
        listings.append(item)
    listings.sort(key=lambda item: (item["unique_visitors"], item["views"]), reverse=True)
    viewer_ids = {event.user_id for event in events if event.user_id}
    consent_rows = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.event_type == "contact_consent",
        CommerceActivityEvent.user_id.in_(viewer_ids or [""]),
    )).all()
    consented_ids = {event.user_id for event in consent_rows}
    reveal_rows = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.event_type == "contact_revealed",
    )).all()
    revealed_ids = {(event.extra_data or {}).get("viewer_user_id") for event in reveal_rows}
    visitor_rows = {}
    for event in events:
        if not event.user_id:
            continue
        viewer = db.get(User, event.user_id)
        if not viewer or viewer.role.code != "customer":
            continue
        row = visitor_rows.setdefault(viewer.id, {
            "user_id": viewer.id,
            "name": viewer.full_name or "Customer",
            "visits": 0,
            "contact_consent": viewer.id in consented_ids,
            "phone_masked": ("••••••" + str(viewer.phone)[-2:]) if viewer.phone else None,
            "phone": viewer.phone if viewer.id in revealed_ids and viewer.id in consented_ids else None,
            "last_seen_at": event.created_at,
        })
        row["visits"] += 1
        if event.created_at and (not row["last_seen_at"] or event.created_at > row["last_seen_at"]):
            row["last_seen_at"] = event.created_at
    visitors = sorted(visitor_rows.values(), key=lambda row: row["last_seen_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return {
        "tenant": {"id": tenant.id, "name": tenant.display_name, "slug": tenant.slug},
        "total_views": sum(item["views"] for item in listings),
        "unique_visitors": len(unique_visitors),
        "product_listings": sum(1 for item in listings if item["listing_type"] == "product"),
        "service_listings": sum(1 for item in listings if item["listing_type"] == "service"),
        "listings": listings,
        "visitors": visitors,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
    }


@router.post("/listing-contact-consent")
def listing_contact_consent(
    payload: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """A customer explicitly opts in to sharing their saved phone with this retailer."""
    if user.role.code != "customer":
        raise HTTPException(403, "Only customer accounts can share contact details with a provider.")
    if not user.phone:
        raise HTTPException(400, "Add a contact number to your customer profile before sharing it.")
    kind = str(payload.get("listing_type") or "").strip().lower()
    listing_id = str(payload.get("listing_id") or "").strip()
    tenant_id = str(payload.get("tenant_id") or "").strip()
    if kind not in ("product", "service") or not listing_id or not tenant_id:
        raise HTTPException(400, "A valid product or service listing is required.")
    tenant = db.get(Tenant, tenant_id)
    if not tenant or tenant.status != "active" or not tenant.account_enabled or tenant.deleted_at:
        raise HTTPException(404, "Retailer listing is not available.")
    if kind == "product":
        listing = db.get(Product, listing_id)
        if not listing or listing.status != "approved" or not listing.is_published or listing.is_archived:
            raise HTTPException(404, "Product listing is not available.")
        owner_ids = {listing.tenant_id, listing.retailer_id, listing.created_by}
        tenant_owner = db.scalar(select(Tenant.owner_user_id).where(Tenant.id == tenant.id))
        if listing.tenant_id != tenant.id and not (tenant_owner and tenant_owner in owner_ids):
            raise HTTPException(404, "Product does not belong to this retailer.")
        name = listing.name
        product_id = listing.id
    else:
        listing = db.get(ServiceListing, listing_id)
        if not listing or listing.tenant_id != tenant.id or listing.status != "published":
            raise HTTPException(404, "Service listing is not available.")
        name = listing.name
        product_id = None
    view_events = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.event_type == "listing_viewed",
    )).all()
    if not any((event.extra_data or {}).get("listing_type") == kind
               and (event.extra_data or {}).get("listing_id") == listing_id for event in view_events):
        raise HTTPException(409, "Open this product or service listing before sharing your contact details.")
    existing = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.event_type == "contact_consent",
    )).all()
    if not any((event.extra_data or {}).get("listing_type") == kind
               and (event.extra_data or {}).get("listing_id") == listing_id for event in existing):
        db.add(CommerceActivityEvent(
            user_id=user.id, tenant_id=tenant.id, product_id=product_id,
            event_type="contact_consent", product_name=name[:220],
            extra_data={"listing_type": kind, "listing_id": listing_id, "consented": True},
        ))
        db.commit()
    return {"consented": True, "message": "Your contact number may be shared with this retailer after their paid unlock."}


@router.post("/provider/contact-reveal/order")
def create_contact_reveal_order(
    payload: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code == "super_admin" or not can_manage(db, user):
        raise HTTPException(403, "Only a retailer service provider can unlock customer contacts.")
    tenant = tenant_for_user(db, user)
    viewer_id = str(payload.get("viewer_user_id") or "").strip()
    viewer = db.get(User, viewer_id)
    if not viewer or viewer.role.code != "customer" or not viewer.is_active or not viewer.phone:
        raise HTTPException(404, "Customer contact is not available.")
    consent_events = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == viewer.id,
        CommerceActivityEvent.event_type == "contact_consent",
    )).all()
    if not consent_events:
        raise HTTPException(403, "This customer has not consented to share their contact number.")
    viewed_events = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == viewer.id,
        CommerceActivityEvent.event_type == "listing_viewed",
    )).all()
    if not viewed_events:
        raise HTTPException(404, "No eligible customer visit was found for this retailer.")
    existing_reveals = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.event_type == "contact_revealed",
    )).all()
    if any((event.extra_data or {}).get("viewer_user_id") == viewer.id for event in existing_reveals):
        return {"already_unlocked": True, "viewer_user_id": viewer.id}
    creds = menmozhi_credentials(db)
    if not creds.get("key_id") or not creds.get("key_secret"):
        raise HTTPException(503, "Super Admin must configure the platform Razorpay credentials.")
    if creds.get("mode") == "live" and __import__("app.core.config", fromlist=["settings"]).settings.APP_ENV.lower() != "production":
        raise HTTPException(503, "Live contact unlock payments require APP_ENV=production.")
    purchase_id = str(uuid.uuid4())
    try:
        response = requests.post(
            f"{creds['api_base_url']}/v1/orders",
            auth=(creds["key_id"], creds["key_secret"]),
            json={"amount": 900, "currency": "INR", "receipt": "CONTACT-" + purchase_id[:20],
                  "notes": {"purpose": "listing_contact_reveal", "purchase_id": purchase_id,
                            "tenant_id": tenant.id, "provider_user_id": user.id, "viewer_user_id": viewer.id}},
            timeout=20,
        )
        response.raise_for_status()
        gateway_order = response.json()
    except Exception:
        raise HTTPException(502, "Unable to create the ₹9 contact-unlock payment. No contact details were revealed.")
    event = CommerceActivityEvent(
        user_id=user.id, tenant_id=tenant.id, event_type="contact_reveal_order",
        product_name=(viewer.full_name or "Customer")[:220], unit_price=Decimal("9.00"),
        currency="INR",
        extra_data={"purchase_id": purchase_id, "viewer_user_id": viewer.id,
                    "gateway_order_id": gateway_order["id"], "status": "created"},
    )
    db.add(event)
    db.commit()
    return {"purchase_event_id": event.id, "already_unlocked": False,
            "razorpay": {"key_id": creds["key_id"], "order_id": gateway_order["id"],
                         "amount": gateway_order["amount"], "currency": gateway_order["currency"],
                         "mode": creds.get("mode", "live")}}


@router.post("/provider/contact-reveal/verify")
def verify_contact_reveal_order(
    payload: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code == "super_admin" or not can_manage(db, user):
        raise HTTPException(403, "Only a retailer service provider can unlock customer contacts.")
    tenant = tenant_for_user(db, user)
    event = db.scalar(select(CommerceActivityEvent).where(
        CommerceActivityEvent.id == str(payload.get("purchase_event_id") or ""),
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.event_type == "contact_reveal_order",
    ).with_for_update())
    if not event:
        raise HTTPException(404, "Contact-unlock payment was not found.")
    details = dict(event.extra_data or {})
    viewer_id = str(details.get("viewer_user_id") or "")
    if details.get("status") == "captured":
        return {"verified": True, "already_unlocked": True, "viewer_user_id": viewer_id}
    payment_id = str(payload.get("razorpay_payment_id") or "")
    signature = str(payload.get("razorpay_signature") or "")
    if not payment_id or not signature:
        raise HTTPException(400, "Razorpay payment details are incomplete.")
    creds = menmozhi_credentials(db)
    expected = hmac.new(creds["key_secret"].encode(),
                        f"{details.get('gateway_order_id')}|{payment_id}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(400, "Razorpay signature verification failed.")
    try:
        response = requests.get(
            f"{creds['api_base_url']}/v1/payments/{payment_id}",
            auth=(creds["key_id"], creds["key_secret"]), timeout=15,
        )
        response.raise_for_status()
        payment = response.json()
    except Exception:
        raise HTTPException(502, "Unable to confirm Razorpay payment. Contact details remain locked.")
    if (payment.get("status") != "captured"
            or str(payment.get("order_id")) != str(details.get("gateway_order_id"))
            or int(payment.get("amount") or 0) != 900
            or str(payment.get("currency") or "").upper() != "INR"):
        raise HTTPException(409, "The ₹9 contact-unlock payment has not been captured.")
    used = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.event_type == "contact_revealed",
    )).all()
    if any((row.extra_data or {}).get("payment_id") == payment_id for row in used):
        raise HTTPException(409, "This Razorpay payment has already been applied.")
    viewer = db.get(User, viewer_id)
    if not viewer or viewer.role.code != "customer" or not viewer.phone:
        raise HTTPException(404, "Customer contact is no longer available.")
    consent_events = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == viewer.id,
        CommerceActivityEvent.event_type == "contact_consent",
    )).all()
    if not consent_events:
        raise HTTPException(403, "Customer contact-sharing consent is no longer available.")
    details["status"] = "captured"
    details["payment_id"] = payment_id
    details["captured_at"] = datetime.now(timezone.utc).isoformat()
    event.extra_data = details
    db.add(CommerceActivityEvent(
        user_id=user.id, tenant_id=tenant.id, event_type="contact_revealed",
        product_name=(viewer.full_name or "Customer")[:220], unit_price=Decimal("9.00"),
        currency="INR",
        extra_data={"viewer_user_id": viewer.id, "payment_id": payment_id,
                    "purchase_event_id": event.id},
    ))
    db.commit()
    return {"verified": True, "already_unlocked": False, "viewer_user_id": viewer.id}


@router.get("/provider/contact-reveals")
def provider_contact_reveals(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code == "super_admin" or not can_manage(db, user):
        raise HTTPException(403, "Only a retailer service provider can view unlocked customer contacts.")
    tenant = tenant_for_user(db, user)
    events = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.user_id == user.id,
        CommerceActivityEvent.event_type == "contact_revealed",
    ).order_by(CommerceActivityEvent.created_at.desc())).all()
    contacts = []
    for event in events:
        viewer_id = str((event.extra_data or {}).get("viewer_user_id") or "")
        viewer = db.get(User, viewer_id)
        if not viewer or viewer.role.code != "customer" or not viewer.phone:
            continue
        consent_events = db.scalars(select(CommerceActivityEvent).where(
            CommerceActivityEvent.tenant_id == tenant.id,
            CommerceActivityEvent.user_id == viewer.id,
            CommerceActivityEvent.event_type == "contact_consent",
        )).all()
        if not consent_events:
            continue
        contacts.append({"user_id": viewer.id, "name": viewer.full_name,
                         "phone": viewer.phone,
                         "unlocked_at": event.created_at})
    return {"items": contacts, "total": len(contacts)}
