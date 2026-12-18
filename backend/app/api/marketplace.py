from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import re, uuid, secrets, hashlib, hmac, requests
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Header
from pydantic import BaseModel, Field
from sqlalchemy import select, or_, and_, func
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models import User, Tenant, Category, BusinessSetting
from app.models.services import ServiceListing, ServiceBooking
from app.models.service_reviews import ServiceReview
from app.api.deps import current_user, optional_current_user, has_permission
from app.services.tenancy import tenant_for_user, resolve_public_tenant, tenant_setting, save_tenant_setting
from app.core.storage import PRODUCT_UPLOADS
from app.services.service_booking_notifications import notify_service_booking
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




def _business_json(db, key):
    row=db.scalar(select(BusinessSetting).where(BusinessSetting.key==key))
    if not row:
        row=BusinessSetting(key=key,value={});db.add(row);db.flush()
    if not isinstance(row.value,dict): row.value={}
    return row


@router.get("/admin/services")
def admin_search_services(q:str|None=None,email:str|None=None,mobile:str|None=None,
    category_id:str|None=None,created_from:datetime|None=None,created_to:datetime|None=None,
    status:str|None=None,page:int=1,page_size:int=25,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="super_admin": raise HTTPException(403,"Super Admin access required.")
    query=select(ServiceListing,Tenant,User,Category).join(Tenant,Tenant.id==ServiceListing.tenant_id).join(User,User.id==Tenant.owner_user_id).outerjoin(Category,Category.id==ServiceListing.category_id)
    if q:
        term=f"%{q.strip()}%"
        query=query.where(or_(ServiceListing.name.ilike(term),ServiceListing.description.ilike(term),Tenant.display_name.ilike(term),Tenant.slug.ilike(term)))
    if email: query=query.where(User.email.ilike(f"%{email.strip()}%"))
    if mobile: query=query.where(User.phone.ilike(f"%{mobile.strip()}%"))
    if category_id: query=query.where(ServiceListing.category_id==category_id)
    if category: query=query.where(Category.name.ilike(f"%{category.strip()}%"))
    if created_from: query=query.where(ServiceListing.created_at>=created_from)
    if created_to: query=query.where(ServiceListing.created_at<=created_to)
    if status: query=query.where(ServiceListing.status==status)
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows=db.execute(query.order_by(ServiceListing.created_at.desc()).offset((max(1,page)-1)*min(100,max(1,page_size))).limit(min(100,max(1,page_size)))).all()
    return {"items":[{"service":service_out(s,db),"tenant":{"id":t.id,"slug":t.slug,"name":t.display_name},"owner":{"name":u.full_name,"email":u.email,"mobile":u.phone},"category":cat.name if cat else "Uncategorised","created_at":s.created_at.isoformat() if s.created_at else None} for s,t,u,cat in rows],"total":total,"page":max(1,page),"page_size":min(100,max(1,page_size)),"pages":(total+min(100,max(1,page_size))-1)//min(100,max(1,page_size))}


@router.put("/admin/service-contact-access/{customer_id}")
def set_customer_contact_access(customer_id:str,data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="super_admin": raise HTTPException(403,"Super Admin access required.")
    customer=db.get(User,customer_id)
    if not customer or customer.role.code!="customer": raise HTTPException(404,"Customer account not found.")
    allowance=max(0,min(500,int(data.get("free_contacts",3))))
    row=_business_json(db,"service_contact_override:"+customer_id)
    row.value={"free_contacts":allowance,"updated_by":user.id,"updated_at":datetime.now(timezone.utc).isoformat()}
    db.commit()
    return {"customer_id":customer_id,"free_contacts":allowance}


@router.put("/admin/service-contact-access")
def set_customer_contact_access_by_email(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="super_admin": raise HTTPException(403,"Super Admin access required.")
    email=str(data.get("email") or "").strip().lower()
    customer=db.scalar(select(User).where(func.lower(User.email)==email))
    if not customer or customer.role.code!="customer": raise HTTPException(404,"Customer account not found.")
    allowance=max(3,min(500,int(data.get("free_contacts",3))))
    row=_business_json(db,"service_contact_override:"+customer.id)
    row.value={"free_contacts":allowance,"updated_by":user.id,"updated_at":datetime.now(timezone.utc).isoformat()}
    db.commit()
    return {"customer_email":customer.email,"free_contacts":allowance}


@router.get("/storefront/services/{service_slug}/contact")
def reveal_service_contact(service_slug:str,request:Request,tenant_slug:str|None=None,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db)):
    tenant=resolve_public_tenant(db,tenant_slug,request.headers.get("host"))
    row=db.scalar(select(ServiceListing).where(ServiceListing.tenant_id==tenant.id,ServiceListing.slug==service_slug,ServiceListing.status=="published"))
    if not row: raise HTTPException(404,"Service not found.")
    profile=tenant_setting(db,tenant.id,"business_profile",{}) or {}
    email=str(profile.get("email") or "")
    phone=str(profile.get("phone") or row.contact_phone or "")
    if user and user.role.code=="super_admin": return {"unlocked":True,"email":email,"phone":phone,"free_remaining":999}
    if not user or user.role.code!="customer": return {"unlocked":False,"email_masked":_mask_email(email),"phone_masked":_mask_phone(phone),"free_remaining":0,"message":"Sign in as a customer to view provider contacts."}
    category_key=str(row.category_id or "all")
    access_key=f"service_contact_access:{user.id}:{category_key}"
    access=_business_json(db,access_key)
    state=access.value
    viewed=list(state.get("viewed_tenants") or [])
    override=_business_json(db,"service_contact_override:"+user.id).value
    free_limit=max(3,int(override.get("free_contacts",3) or 3))
    unlocked=bool(state.get("paid_unlocked"))
    already=tenant.id in viewed
    if not already and not unlocked and len(viewed)>=free_limit:
        db.commit()
        return {"unlocked":False,"email_masked":_mask_email(email),"phone_masked":_mask_phone(phone),"free_remaining":0,"payment_required":True,"price":49,"message":"You have used your free provider contacts for this service category."}
    if not already and not unlocked:
        viewed.append(tenant.id);state["viewed_tenants"]=viewed;access.value=state
    db.commit()
    return {"unlocked":True,"email":email,"phone":phone,"free_remaining":max(0,free_limit-len(viewed)),"paid_unlocked":unlocked}


def _mask_email(value):
    if "@" not in value:return "Hidden"
    name,domain=value.split("@",1)
    return (name[:1]+"***@" + domain) if name else "***@"+domain


def _mask_phone(value):
    digits="".join(ch for ch in value if ch.isdigit())
    return ("+" if value.strip().startswith("+") else "")+"••••••"+digits[-4:] if digits else "Hidden"


@router.post("/service-contacts/unlock/order")
def create_service_contact_unlock(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="customer": raise HTTPException(403,"Customer account required.")
    category_id=str(data.get("category_id") or "all")
    credentials=menmozhi_credentials(db)
    response=requests.post(credentials["api_base_url"]+"/v1/orders",auth=(credentials["key_id"],credentials["key_secret"]),json={"amount":4900,"currency":"INR","receipt":"svc-"+uuid.uuid4().hex[:18],"notes":{"user_id":user.id,"category_id":category_id,"purpose":"service_contact_unlock"}},timeout=20)
    if response.status_code>=400: raise HTTPException(502,"Unable to create contact unlock payment order.")
    order=response.json()
    row=_business_json(db,"service_contact_payment:"+order["id"])
    row.value={"user_id":user.id,"category_id":category_id,"amount":4900,"status":"created"}
    db.commit()
    return {"order_id":order["id"],"amount":4900,"currency":"INR","key_id":credentials["key_id"]}


@router.post("/service-contacts/unlock/verify")
def verify_service_contact_unlock(data:dict,user:User=Depends(current_user),db:Session=Depends(get_db)):
    order_id=str(data.get("razorpay_order_id") or "")
    payment_id=str(data.get("razorpay_payment_id") or "")
    signature=str(data.get("razorpay_signature") or "")
    row=_business_json(db,"service_contact_payment:"+order_id)
    if row.value.get("user_id")!=user.id or row.value.get("status")=="paid": raise HTTPException(404,"Payment order not found.")
    credentials=menmozhi_credentials(db)
    expected=hmac.new(credentials["key_secret"].encode(),f"{order_id}|{payment_id}".encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,signature): raise HTTPException(400,"Payment signature verification failed.")
    check=requests.get(credentials["api_base_url"]+"/v1/payments/"+payment_id,auth=(credentials["key_id"],credentials["key_secret"]),timeout=20)
    if check.status_code>=400 or check.json().get("order_id")!=order_id or check.json().get("status")!="captured" or int(check.json().get("amount",0))!=4900:
        raise HTTPException(400,"Payment is not captured or does not match the contact unlock amount.")
    row.value={**row.value,"status":"paid","payment_id":payment_id}
    access=_business_json(db,f"service_contact_access:{user.id}:{row.value.get('category_id') or 'all'}")
    access.value={**access.value,"paid_unlocked":True,"paid_at":datetime.now(timezone.utc).isoformat()}
    db.commit()
    return {"success":True,"message":"Provider contacts unlocked for this service category."}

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

@router.get("/admin/services")
def admin_search_services(q:str|None=None,email:str|None=None,mobile:str|None=None,category_id:str|None=None,category:str|None=None,
    created_from:datetime|None=None,created_to:datetime|None=None,status:str|None=None,
    page:int=1,page_size:int=25,user:User=Depends(current_user),db:Session=Depends(get_db)):
    if user.role.code!="super_admin": raise HTTPException(403,"Super Admin access required.")
    query=select(ServiceListing,Tenant,User,Category).join(Tenant,Tenant.id==ServiceListing.tenant_id).join(User,User.id==Tenant.owner_user_id).outerjoin(Category,Category.id==ServiceListing.category_id)
    if q:
        term=f"%{q.strip()}%"
        query=query.where(or_(ServiceListing.name.ilike(term),ServiceListing.description.ilike(term),Tenant.display_name.ilike(term),Tenant.slug.ilike(term)))
    if email: query=query.where(User.email.ilike(f"%{email.strip()}%"))
    if mobile: query=query.where(User.phone.ilike(f"%{mobile.strip()}%"))
    if category_id: query=query.where(ServiceListing.category_id==category_id)
    if created_from: query=query.where(ServiceListing.created_at>=created_from)
    if created_to: query=query.where(ServiceListing.created_at<=created_to)
    if status: query=query.where(ServiceListing.status==status)
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    size=min(100,max(1,page_size));page=max(1,page)
    rows=db.execute(query.order_by(ServiceListing.created_at.desc()).offset((page-1)*size).limit(size)).all()
    return {"items":[{"service":service_out(s,db),"tenant":{"id":t.id,"slug":t.slug,"name":t.display_name},"owner":{"name":u.full_name,"email":u.email,"mobile":u.phone},"category":cat.name if cat else "Uncategorised","created_at":s.created_at.isoformat() if s.created_at else None} for s,t,u,cat in rows],"total":total,"page":page,"page_size":size,"pages":(total+size-1)//size}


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
    profile=tenant_setting(db,tenant.id,"business_profile",{}) or {}
    branding=tenant_setting(db,tenant.id,"business_branding",{}) or {}
    profile=profile if isinstance(profile,dict) else {}
    branding=branding if isinstance(branding,dict) else {}
    return {"tenant":{"slug":tenant.slug,"name":profile.get("display_name") or tenant.display_name,
        "legal_name":profile.get("legal_name") or "","tagline":profile.get("tagline") or "",
        "description":profile.get("description") or profile.get("about") or "",
        "email_masked":_mask_email(str(profile.get("email") or "")),
        "phone_masked":_mask_phone(str(profile.get("phone") or "")),
        "website":profile.get("website") or "","logo_url":branding.get("logo_url"),
        "cover_image_url":branding.get("cover_image_url") or profile.get("cover_image_url"),
        "address":profile.get("address") or profile.get("address_line1") or "",
        "city":profile.get("city") or "","state":profile.get("state") or "",
        "pincode":profile.get("pincode") or profile.get("postal_code") or "",
        "country":profile.get("country") or "India"},
        "items":[{k:v for k,v in service_out(x,db).items() if k!="contact_phone"} for x in rows]}

@router.get("/storefront/services/{service_slug}")
def public_service(service_slug:str,request:Request,tenant_slug:str|None=None,user:User|None=Depends(optional_current_user),db:Session=Depends(get_db)):
    tenant=resolve_public_tenant(db,tenant_slug,request.headers.get("host"))
    row=db.scalar(select(ServiceListing).where(ServiceListing.tenant_id==tenant.id,ServiceListing.slug==service_slug,ServiceListing.status=="published"))
    if not row: raise HTTPException(404,"Service not found.")
    result = service_out(row, db)
    result.pop("contact_phone", None)
    profile = tenant_setting(db, tenant.id, "business_profile", {})
    branding = tenant_setting(db, tenant.id, "business_branding", {})
    profile = profile if isinstance(profile, dict) else {}
    branding = branding if isinstance(branding, dict) else {}
    result["provider"] = {
        "tenant_slug": tenant.slug, "display_name": profile.get("display_name") or tenant.display_name,
        "legal_name": profile.get("legal_name") or "", "tagline": profile.get("tagline") or "",
        "description": profile.get("description") or profile.get("about") or "",
        "email_masked": _mask_email(str(profile.get("email") or "")),
        "phone_masked": _mask_phone(str(profile.get("phone") or row.contact_phone or "")),
        "website": profile.get("website") or "", "logo_url": branding.get("logo_url"),
        "cover_image_url": branding.get("cover_image_url") or profile.get("cover_image_url"),
        "address": profile.get("address") or profile.get("address_line1") or "",
        "city": profile.get("city") or "", "state": profile.get("state") or "",
        "pincode": profile.get("pincode") or profile.get("postal_code") or "",
        "country": profile.get("country") or "India",
        "business_hours": profile.get("business_hours") or profile.get("working_hours") or {},
        "business_type": profile.get("business_type") or "",
        "products_offered": [],
        "services_offered": [],
    }
    from app.models.catalog import Product
    product_names=db.scalars(select(Product.name).where(Product.tenant_id==tenant.id,Product.is_archived.is_(False),Product.is_published.is_(True),Product.status=="approved").order_by(Product.name).limit(12)).all()
    service_names=db.scalars(select(ServiceListing.name).where(ServiceListing.tenant_id==tenant.id,ServiceListing.status=="published").order_by(ServiceListing.name).limit(20)).all()
    result["provider"]["products_offered"]=product_names
    result["provider"]["services_offered"]=service_names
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
