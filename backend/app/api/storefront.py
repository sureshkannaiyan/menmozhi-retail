import json
from decimal import Decimal
from datetime import datetime, timezone
import re
from functools import lru_cache

from openai import OpenAI
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, or_, and_, func, exists
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.catalog import Product, ProductImage, ProductVariant, Category, Inventory
from app.models.core import BusinessSetting, Branch, User, Tenant, TenantSetting, Role, AuditLog, UserSession
from app.core.security import hash_password, validate_password_strength
from app.api.deps import current_user, optional_current_user, has_permission, allow_roles
from app.core.config import settings
from app.api.commerce import money
from app.services.vto_eligibility import vto_category_allowed
from app.services.listing_analytics import record_listing_view
from app.models.services import ServiceListing
from app.models.marketplace_finance import MarketplaceListingSubscription
from app.services.tenancy import (
    tenant_for_user,
    resolve_public_tenant,
    tenant_setting,
    save_tenant_setting,
    unique_tenant_slug,
)

router = APIRouter(prefix="/storefront", tags=["storefront"])


def storefront_manage_access(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role.code in ("admin", "super_admin") or has_permission(db, user, "storefront.manage"):
        return user
    raise HTTPException(403, "Missing permission: storefront.manage")


def managed_tenant(db: Session, user: User, tenant_slug: str | None = None):
    if user.role.code != "super_admin":
        return tenant_for_user(db, user)
    if not tenant_slug:
        raise HTTPException(400, "Super Admin must select a retailer tenant.")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug.strip().lower()))
    if not tenant:
        raise HTTPException(404, "Retailer tenant not found.")
    return tenant


def public_tenant(db: Session, request: Request, tenant_slug: str | None):
    return resolve_public_tenant(db, tenant_slug, request.headers.get("host"))


def inventory_branch_scope(branch_id=None, tenant_id=None, owner_user_id=None):
    if branch_id:
        return or_(Inventory.branch_id.is_(None), Inventory.branch_id == branch_id)
    active_branch_ids = select(Branch.id).where(
        Branch.is_active.is_(True),
        or_(
            Branch.tenant_id == tenant_id,
            and_(Branch.tenant_id.is_(None), Branch.retailer_id == owner_user_id),
        ),
    )
    return or_(Inventory.branch_id.is_(None), Inventory.branch_id.in_(active_branch_ids))


def has_variant_inventory(db, product_id, variant_id, branch_scope=None):
    filters = [
        Inventory.product_id == product_id,
        Inventory.variant_id == variant_id,
    ]
    if branch_scope is not None:
        filters.append(branch_scope)
    tracked = exists(select(Inventory.id).where(*filters))
    return bool(db.scalar(select(tracked)))


def available_stock(db, product_id, variant_id=None, branch_id=None, tenant_id=None, owner_user_id=None):
    total = db.scalar(
        select(func.coalesce(func.sum(Inventory.quantity - Inventory.reserved_quantity), 0))
        .where(
            Inventory.product_id == product_id,
            Inventory.variant_id == variant_id,
            inventory_branch_scope(branch_id, tenant_id, owner_user_id),
        )
    )
    return max(0, int(total or 0))


def product_payload(p, db, tenant_id, branch_id=None):
    images = db.scalars(
        select(ProductImage).where(ProductImage.product_id == p.id)
        .order_by(ProductImage.sort_order, ProductImage.created_at)
    ).all()
    variants = db.scalars(
        select(ProductVariant).where(
            ProductVariant.product_id == p.id,
            or_(ProductVariant.tenant_id == tenant_id, ProductVariant.tenant_id.is_(None)),
            ProductVariant.is_active.is_(True),
        )
    ).all()
    base_stock = available_stock(db, p.id, None, branch_id, tenant_id, (p.retailer_id or p.created_by))
    variant_payload = []
    unmanaged_variant_exists = False
    tracked_variant_stock = 0
    for v in variants:
        variant_managed = has_variant_inventory(db, p.id, v.id, inventory_branch_scope(branch_id, tenant_id, (p.retailer_id or p.created_by)))
        vstock = available_stock(db, p.id, v.id, branch_id, tenant_id, (p.retailer_id or p.created_by)) if variant_managed else base_stock
        if variant_managed:
            tracked_variant_stock += vstock
        else:
            unmanaged_variant_exists = True
        variant_payload.append({
            "id": v.id,
            "sku": v.sku,
            "name": v.name,
            "attributes": v.attributes or {},
            "selling_price": str(v.selling_price) if v.selling_price is not None else None,
            "image_url": v.image_url,
            "stock": vstock,
            "in_stock": vstock > 0,
            "stock_shared": not variant_managed,
        })
    stock = tracked_variant_stock + (base_stock if unmanaged_variant_exists or not variants else 0)
    return {
        "id": p.id,
        "tenant_id": tenant_id,
        "sku": p.sku,
        "name": p.name,
        "category_id": p.category_id,
        "brand": p.brand,
        "description": p.description,
        "attributes": p.attributes or {},
        "selling_price": str(p.discount_price or p.selling_price),
        "delivery_fee": str((p.attributes or {}).get("delivery_fee", 0) or 0),
        "mrp": str(p.selling_price),
        "currency": p.currency,
        "tax_rate": str(p.tax_rate),
        "vto_eligible": bool(p.vto_eligible and vto_category_allowed(db.get(Category,p.category_id) if p.category_id else None)),
        "stock": stock,
        "in_stock": stock > 0,
        "stock_status": "in_stock" if stock > 0 else "out_of_stock",
        "images": [
            {"id": i.id, "image_url": i.image_url, "alt_text": i.alt_text, "is_primary": i.is_primary}
            for i in images
        ],
        "variants": variant_payload,
    }


@router.get("/admin/tenants")
def storefront_admin_tenants(
    q: str | None = None,
    location: str | None = None,
    pincode: str | None = None,
    state: str | None = None,
    page: int = 1,
    page_size: int = 20,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Search and paginate retailers by store, owner name, email or mobile."""
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    query = (q or "").strip()
    stmt = select(Tenant)
    if query:
        pattern = f"%{query}%"
        owner_match = select(User.id).where(
            User.id == Tenant.owner_user_id,
            or_(User.full_name.ilike(pattern), User.email.ilike(pattern), User.phone.ilike(pattern)),
        ).exists()
        stmt = stmt.where(or_(Tenant.display_name.ilike(pattern), Tenant.slug.ilike(pattern), owner_match))
    if state and state.strip():
        stmt = stmt.where(select(Branch.id).where(
            Branch.tenant_id == Tenant.id, Branch.state.ilike(f"%{state.strip()}%")
        ).exists())
    if pincode and pincode.strip():
        stmt = stmt.where(select(Branch.id).where(
            Branch.tenant_id == Tenant.id, Branch.pincode.ilike(f"%{pincode.strip()}%")
        ).exists())
    if location and location.strip():
        pattern = f"%{location.strip()}%"
        stmt = stmt.where(select(Branch.id).where(
            Branch.tenant_id == Tenant.id,
            or_(Branch.address.ilike(pattern), Branch.city.ilike(pattern), Branch.state.ilike(pattern))
        ).exists())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    tenants = db.scalars(stmt.order_by(Tenant.display_name, Tenant.slug)
                         .offset((page - 1) * page_size).limit(page_size)).all()
    items = []
    for tenant in tenants:
        owner = db.get(User, tenant.owner_user_id)
        vto = tenant_setting(db, tenant.id, "virtual_tryon", {})
        branding = tenant_setting(db, tenant.id, "business_branding", {})
        items.append({
            "id": tenant.id, "slug": tenant.slug, "name": tenant.display_name,
            "display_name": tenant.display_name, "custom_domain": tenant.custom_domain,
            "status": tenant.status, "account_enabled": bool(tenant.account_enabled),
            "marketplace_visible": tenant.marketplace_visible,
            "marketplace_featured": tenant.marketplace_featured,
            "marketplace_subscription_exempt": tenant.marketplace_subscription_exempt,
            "products_subscription_exempt": tenant.products_subscription_exempt,
            "virtual_tryon_enabled": bool(vto.get("enabled", False)),
            "branches": [{"name": b.name, "phone": b.phone, "address": b.address,
                          "city": b.city, "state": b.state, "pincode": b.pincode}
                         for b in db.scalars(select(Branch).where(Branch.tenant_id == tenant.id, Branch.is_active.is_(True))).all()],
            "deleted_at": tenant.deleted_at.isoformat() if tenant.deleted_at else None,
            "primary_color": branding.get("primary_color"), "logo_url": branding.get("logo_url"),
            "owner_email": owner.email if owner else None,
            "owner_name": owner.full_name if owner else None,
            "phone": owner.phone if owner else None,
            "created_at": tenant.created_at.isoformat() if tenant.created_at else None,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}


@router.patch("/admin/tenants/{tenant_id}")
def update_admin_tenant(
    tenant_id: str,
    data: dict,
    request: Request,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Retailer tenant not found.")
    owner = db.get(User, tenant.owner_user_id)
    if not owner:
        raise HTTPException(409, "Retailer administrator account was not found.")

    display_name = str(data.get("display_name", tenant.display_name) or "").strip()
    owner_name = str(data.get("owner_name", owner.full_name) or "").strip()
    owner_email = str(data.get("admin_email", owner.email) or "").strip().lower()
    phone = str(data.get("phone", owner.phone or "") or "").strip() or None
    slug = str(data.get("slug", tenant.slug) or "").strip().lower()
    custom_domain = str(data.get("custom_domain", tenant.custom_domain or "") or "").strip().lower() or None
    status = str(data.get("status", tenant.status) or "").strip().lower()
    products_subscription_exempt = data.get("products_subscription_exempt", tenant.products_subscription_exempt)
    if not isinstance(products_subscription_exempt, bool):
        raise HTTPException(400, "products_subscription_exempt must be boolean.")

    if len(display_name) < 2 or len(display_name) > 160:
        raise HTTPException(400, "Store name must contain 2 to 160 characters.")
    if len(owner_name) < 3 or len(owner_name) > 160:
        raise HTTPException(400, "Retailer name must contain 3 to 160 characters.")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?", slug):
        raise HTTPException(400, "Enter a valid store URL slug.")
    if db.scalar(select(Tenant.id).where(Tenant.slug == slug, Tenant.id != tenant.id)):
        raise HTTPException(409, "This store URL is already in use.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", owner_email):
        raise HTTPException(400, "Enter a valid administrator email.")
    if db.scalar(select(User.id).where(User.email == owner_email, User.id != owner.id)):
        raise HTTPException(409, "This email address is already used by another account.")
    if custom_domain and (len(custom_domain) > 255 or not re.fullmatch(r"(?=.{1,255}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", custom_domain)):
        raise HTTPException(400, "Enter a valid custom domain without https:// or a path.")
    if custom_domain and db.scalar(select(Tenant.id).where(Tenant.custom_domain == custom_domain, Tenant.id != tenant.id)):
        raise HTTPException(409, "This custom domain is already assigned to another tenant.")
    if status not in ("active", "suspended"):
        raise HTTPException(400, "Tenant status must be active or suspended.")

    before = {"display_name": tenant.display_name, "slug": tenant.slug, "custom_domain": tenant.custom_domain,
              "status": tenant.status, "owner_name": owner.full_name, "owner_email": owner.email, "phone": owner.phone}
    tenant.display_name = display_name
    tenant.slug = slug
    tenant.custom_domain = custom_domain
    tenant.status = status
    tenant.products_subscription_exempt = products_subscription_exempt
    owner.full_name = owner_name
    owner.phone = phone
    if owner.email != owner_email:
        owner.email = owner_email
        owner.is_verified = False

    profile = tenant_setting(db, tenant.id, "business_profile", {})
    profile.update({"display_name": display_name, "legal_name": display_name, "email": owner_email, "phone": phone or ""})
    save_tenant_setting(db, tenant.id, "business_profile", profile)
    db.add(AuditLog(
        actor_user_id=user.id,
        action="tenant.update",
        resource_type="tenant",
        resource_id=tenant.id,
        before_data=before,
        after_data={"display_name": display_name, "slug": slug, "custom_domain": custom_domain,
                    "status": status, "owner_name": owner_name, "owner_email": owner_email, "phone": phone,
                    "products_subscription_exempt": products_subscription_exempt},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    return {
        "id": tenant.id, "slug": tenant.slug, "name": tenant.display_name, "display_name": tenant.display_name,
        "custom_domain": tenant.custom_domain, "status": tenant.status, "owner_email": owner.email,
        "owner_name": owner.full_name, "phone": owner.phone,
        "products_subscription_exempt": tenant.products_subscription_exempt,
    }


@router.get("/tenants")
def storefront_tenants(db: Session = Depends(get_db)):
    """Public directory of active retailer storefronts."""
    rows = db.scalars(
        select(Tenant).where(Tenant.status == "active", Tenant.account_enabled.is_(True), Tenant.deleted_at.is_(None), Tenant.marketplace_visible.is_(True)).order_by(Tenant.marketplace_featured.desc(), Tenant.display_name, Tenant.id)
    ).all()
    items = []
    for tenant in rows:
        profile = tenant_setting(db, tenant.id, "business_profile")
        branding = tenant_setting(db, tenant.id, "business_branding")
        items.append({
            "id": tenant.id,
            "slug": tenant.slug,
            "name": profile.get("display_name") or tenant.display_name,
            "custom_domain": tenant.custom_domain,
            "logo_url": branding.get("logo_url"),
            "primary_color": branding.get("primary_color") or "#2456a6",
        })
    return {"items": items}


@router.get("/current-tenant")
def storefront_current_tenant(
    tenant_slug: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    return {
        "id": tenant.id,
        "slug": tenant.slug,
        "name": tenant.display_name,
        "custom_domain": tenant.custom_domain,
        "status": tenant.status,
    }


@router.get("/config")
def storefront_config(request: Request, tenant_slug: str | None = None, db: Session = Depends(get_db)):
    tenant = public_tenant(db, request, tenant_slug)
    owner = db.get(User, tenant.owner_user_id)
    identity = tenant_setting(db, tenant.id, "business_profile", {})
    branding = tenant_setting(db, tenant.id, "business_branding", {})
    homepage = tenant_setting(db, tenant.id, "homepage_settings", {})
    identity = {
        "display_name": tenant.display_name,
        "legal_name": tenant.display_name,
        "currency": "INR",
        **(identity if isinstance(identity, dict) else {}),
    }
    return {
        "tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.display_name, "custom_domain": tenant.custom_domain},
        "business": identity,
        "branding": branding,
        "homepage": homepage,
        "currency": identity.get("currency", "INR"),
        "virtual_tryon_enabled": bool(tenant_setting(db,tenant.id,"virtual_tryon",{}).get("enabled",False)),
    }


@router.patch("/admin/tenants/{tenant_id}/virtual-tryon")
def update_tenant_virtual_tryon(tenant_id: str, data: dict, user: User = Depends(allow_roles("super_admin")), db: Session = Depends(get_db)):
    tenant=db.get(Tenant,tenant_id)
    if not tenant:
        raise HTTPException(404,"Retailer tenant not found.")
    enabled=bool(data.get("enabled",False))
    setting=tenant_setting(db,tenant.id,"virtual_tryon",{})
    setting.update({"enabled":enabled,"updated_by":user.id})
    save_tenant_setting(db,tenant.id,"virtual_tryon",setting)
    db.commit()
    return {"tenant_id":tenant.id,"enabled":enabled}


@router.get("/admin/virtual-tryon")
def get_retailer_virtual_tryon(tenant_slug: str | None = None, user: User = Depends(storefront_manage_access), db: Session = Depends(get_db)):
    tenant=managed_tenant(db,user,tenant_slug)
    setting=tenant_setting(db,tenant.id,"virtual_tryon",{})
    return {"enabled":bool(setting.get("enabled",False)),"retailer_enabled":bool(setting.get("retailer_enabled",False)),"available":bool(setting.get("enabled",False))}


@router.put("/admin/virtual-tryon")
def set_retailer_virtual_tryon(data: dict, tenant_slug: str | None = None, user: User = Depends(storefront_manage_access), db: Session = Depends(get_db)):
    tenant=managed_tenant(db,user,tenant_slug)
    setting=tenant_setting(db,tenant.id,"virtual_tryon",{})
    if not setting.get("enabled",False):
        raise HTTPException(403,"Virtual Try-On must first be enabled for this retailer by Super Admin.")
    setting["retailer_enabled"]=bool(data.get("retailer_enabled",False))
    save_tenant_setting(db,tenant.id,"virtual_tryon",setting)
    db.commit()
    return {"enabled":True,"retailer_enabled":setting["retailer_enabled"],"available":True}


@router.get("/branches")
def storefront_branches(request: Request, tenant_slug: str | None = None, db: Session = Depends(get_db)):
    tenant = public_tenant(db, request, tenant_slug)
    rows = db.scalars(
        select(Branch).where(
            Branch.tenant_id == tenant.id,
            Branch.is_active.is_(True),
        ).order_by(Branch.name)
    ).all()
    return [{"id": b.id, "name": b.name, "city": b.city, "state": b.state, "pincode": b.pincode} for b in rows]


@router.get("/categories")
def storefront_categories(request: Request, tenant_slug: str | None = None, db: Session = Depends(get_db)):
    tenant = public_tenant(db, request, tenant_slug)
    rows = db.scalars(
        select(Category).where(
            Category.is_active.is_(True),
            Category.listing_type == 'products',
            or_(Category.tenant_id == tenant.id, Category.tenant_id.is_(None)),
        ).order_by(Category.sort_order, Category.name)
    ).all()
    return [{"id": c.id, "name": c.name, "slug": c.slug, "parent_id": c.parent_id} for c in rows]


def storefront_product_tenant_scope(tenant_id, owner_user_id):
    """Include tenant-tagged products and legacy catalogue rows owned by this retailer."""
    return or_(
        Product.tenant_id == tenant_id,
        and_(
            Product.tenant_id.is_(None),
            or_(Product.retailer_id == owner_user_id, Product.created_by == owner_user_id),
        ),
    )


@router.get("/products")
def storefront_products(
    request: Request,
    tenant_slug: str | None = None,
    q: str | None = None,
    category_id: str | None = None,
    brand: str | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    stock: str | None = None,
    branch_id: str | None = None,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 24,
    user: User | None = Depends(optional_current_user),
    db: Session = Depends(get_db),
):
    tenant = public_tenant(db, request, tenant_slug)
    page = max(1, page)
    page_size = min(60, max(1, page_size))
    query = select(Product).where(
        storefront_product_tenant_scope(tenant.id, tenant.owner_user_id),
        Product.is_archived.is_(False),
        Product.is_published.is_(True),
        Product.status == "approved",
    )
    if branch_id and not db.scalar(select(Branch.id).where(
        Branch.id == branch_id, Branch.tenant_id == tenant.id, Branch.is_active.is_(True)
    )):
        raise HTTPException(404, "Branch not found in this store.")
    if category_id and not db.scalar(select(Category.id).where(
        Category.id == category_id,
        or_(Category.tenant_id == tenant.id, Category.tenant_id.is_(None)),
        Category.is_active.is_(True),
        Category.listing_type == 'products',
    )):
        raise HTTPException(404, "Category not found in this store.")
    if q:
        term = q.strip()
        if term:
            variant_match = exists(select(ProductVariant.id).where(
                ProductVariant.product_id == Product.id,
                or_(ProductVariant.tenant_id == tenant.id, ProductVariant.tenant_id.is_(None)),
                ProductVariant.is_active.is_(True),
                or_(
                    ProductVariant.sku.ilike(f"%{term}%"),
                    ProductVariant.barcode.ilike(f"%{term}%"),
                    ProductVariant.name.ilike(f"%{term}%"),
                ),
            ))
            category_match = exists(select(Category.id).where(
                Category.id == Product.category_id,
                or_(Category.tenant_id == tenant.id, Category.tenant_id.is_(None)),
                Category.listing_type == 'products',
                Category.name.ilike(f"%{term}%"),
            ))
            query = query.where(or_(
                Product.name.ilike(f"%{term}%"),
                Product.sku.ilike(f"%{term}%"),
                Product.barcode.ilike(f"%{term}%"),
                Product.id == term,
                Product.brand.ilike(f"%{term}%"),
                Product.description.ilike(f"%{term}%"),
                variant_match,
                category_match,
            ))
    if category_id:
        query = query.where(Product.category_id == category_id)
    if brand:
        query = query.where(Product.brand.ilike(f"%{brand}%"))
    if min_price is not None:
        query = query.where(func.coalesce(Product.discount_price, Product.selling_price) >= min_price)
    if max_price is not None:
        query = query.where(func.coalesce(Product.discount_price, Product.selling_price) <= max_price)

    stock = (stock or "").strip().lower()
    if stock not in ("", "in_stock", "out_of_stock"):
        stock = ""
    branch_scope = inventory_branch_scope(branch_id, tenant.id, tenant.owner_user_id)
    if stock in ("in_stock", "out_of_stock") or branch_id:
        variant_available = exists(
            select(Inventory.id)
            .join(ProductVariant, ProductVariant.id == Inventory.variant_id)
            .where(
                Inventory.product_id == Product.id,
                or_(ProductVariant.tenant_id == tenant.id, ProductVariant.tenant_id.is_(None)),
                ProductVariant.is_active.is_(True),
                Inventory.quantity > Inventory.reserved_quantity,
                branch_scope,
            )
        )
        active_variants = exists(select(ProductVariant.id).where(
            ProductVariant.product_id == Product.id,
            or_(ProductVariant.tenant_id == tenant.id, ProductVariant.tenant_id.is_(None)),
            ProductVariant.is_active.is_(True),
        ))
        unmanaged_variants = exists(select(ProductVariant.id).where(
            ProductVariant.product_id == Product.id,
            or_(ProductVariant.tenant_id == tenant.id, ProductVariant.tenant_id.is_(None)),
            ProductVariant.is_active.is_(True),
            ~exists(select(Inventory.id).where(
                Inventory.product_id == Product.id,
                Inventory.variant_id == ProductVariant.id,
            )),
        ))
        base_available = exists(select(Inventory.id).where(
            Inventory.product_id == Product.id,
            Inventory.variant_id.is_(None),
            Inventory.quantity > Inventory.reserved_quantity,
            branch_scope,
        ))
        base_relevant = and_(base_available, or_(~active_variants, unmanaged_variants))
        available = or_(variant_available, base_relevant)
        if stock == "in_stock":
            query = query.where(available)
        elif stock == "out_of_stock":
            query = query.where(~available)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    sort = (sort or "newest").strip().lower()
    if sort == "price_low":
        query = query.order_by(func.coalesce(Product.discount_price, Product.selling_price).asc(), Product.created_at.desc(), Product.id.asc())
    elif sort == "price_high":
        query = query.order_by(func.coalesce(Product.discount_price, Product.selling_price).desc(), Product.created_at.desc(), Product.id.asc())
    else:
        query = query.order_by(Product.created_at.desc(), Product.id.desc())
    rows = db.scalars(query.offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [product_payload(p, db, tenant.id, branch_id) for p in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/products/{product_id}")
def storefront_product(
    product_id: str,
    request: Request,
    tenant_slug: str | None = None,
    branch_id: str | None = None,
    user: User | None = Depends(optional_current_user),
    db: Session = Depends(get_db),
):
    tenant = public_tenant(db, request, tenant_slug)
    if branch_id and not db.scalar(select(Branch.id).where(
        Branch.id == branch_id, Branch.tenant_id == tenant.id, Branch.is_active.is_(True)
    )):
        raise HTTPException(404, "Branch not found in this store.")
    product = db.scalar(select(Product).where(
        Product.id == product_id,
        storefront_product_tenant_scope(tenant.id, tenant.owner_user_id),
        Product.is_archived.is_(False),
        Product.is_published.is_(True),
        Product.status == "approved",
    ))
    if not product:
        raise HTTPException(404, "Product not found")
    record_listing_view(
        db, request, user, tenant, "product", product.id, product.name,
        product_id=product.id,
        unit_price=product.discount_price if product.discount_price is not None else product.selling_price,
        currency=product.currency or "INR",
    )
    return product_payload(product, db, tenant.id, branch_id)


@router.get("/admin/tenant")
def storefront_admin_tenant(
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    return {
        "id": tenant.id,
        "slug": tenant.slug,
        "display_name": tenant.display_name,
        "custom_domain": tenant.custom_domain,
        "status": tenant.status,
    }


@router.patch("/admin/tenant")
def storefront_admin_update_tenant(
    data: dict,
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    if user.role.code not in ("admin", "super_admin"):
        raise HTTPException(403, "Only the retailer owner or Super Admin can change the store URL and domain.")
    tenant = managed_tenant(db, user, tenant_slug)
    if set(data) - {"slug", "display_name", "custom_domain", "status"}:
        raise HTTPException(400, "Unsupported tenant setting.")
    if "slug" in data:
        proposed = str(data.get("slug") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", proposed) or len(proposed) > 80:
            raise HTTPException(400, "Store URL must use lowercase letters, numbers and hyphens.")
        tenant.slug = unique_tenant_slug(db, proposed, exclude_tenant_id=tenant.id)
    if "display_name" in data:
        name = str(data.get("display_name") or "").strip()
        if not name or len(name) > 160:
            raise HTTPException(400, "Store name must contain 1 to 160 characters.")
        tenant.display_name = name
    if "status" in data:
        if user.role.code != "super_admin":
            raise HTTPException(403, "Only Super Admin can change tenant activation status.")
        status = str(data.get("status") or "").strip().lower()
        if status not in ("active", "suspended"):
            raise HTTPException(400, "Tenant status must be active or suspended.")
        tenant.status = status
    if "custom_domain" in data:
        domain = str(data.get("custom_domain") or "").strip().lower().rstrip(".") or None
        if domain and (len(domain) > 255 or not re.fullmatch(r"(?=.{4,255}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}", domain)):
            raise HTTPException(400, "Enter a valid hostname without https:// or a path.")
        if domain and db.scalar(select(Tenant.id).where(Tenant.custom_domain == domain, Tenant.id != tenant.id)):
            raise HTTPException(409, "This custom domain is already connected to another store.")
        tenant.custom_domain = domain
    db.commit()
    return {"saved": True, "id": tenant.id, "slug": tenant.slug, "display_name": tenant.display_name, "custom_domain": tenant.custom_domain}


@router.get("/admin/config")
def storefront_admin_config(
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    return {
        "branding": tenant_setting(db, tenant.id, "business_branding", {}),
        "homepage": tenant_setting(db, tenant.id, "homepage_settings", {}),
    }


@router.put("/admin/config")
def storefront_admin_update(
    data: dict,
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    allowed = {"business_branding", "homepage_settings", "business_profile"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported storefront configuration.")
    for key, value in data.items():
        if not isinstance(value, dict):
            raise HTTPException(400, f"{key} must be an object")
        save_tenant_setting(db, tenant.id, key, value)
    db.commit()
    return {"saved": True}


@router.get("/admin/settings")
def commerce_admin_settings(
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    cfg = tenant_setting(db, tenant.id, "commerce_settings", {})
    return {
        "cod_enabled": bool(cfg.get("cod_enabled", settings.COD_ENABLED)),
        "shipping_fee": str(money(cfg.get("shipping_fee", settings.DEFAULT_SHIPPING_FEE))),
    }


@router.put("/admin/settings")
def commerce_admin_update_settings(
    data: dict,
    tenant_slug: str | None = None,
    user: User = Depends(storefront_manage_access),
    db: Session = Depends(get_db),
):
    tenant = managed_tenant(db, user, tenant_slug)
    if set(data) - {"cod_enabled", "shipping_fee"}:
        raise HTTPException(400, "Unsupported commerce setting")
    cfg = tenant_setting(db, tenant.id, "commerce_settings", {})
    cfg = dict(cfg)
    if "cod_enabled" in data:
        if not isinstance(data["cod_enabled"], bool):
            raise HTTPException(400, "cod_enabled must be true or false")
        cfg["cod_enabled"] = data["cod_enabled"]
    if "shipping_fee" in data:
        try:
            fee = money(data["shipping_fee"])
        except Exception:
            raise HTTPException(400, "Invalid shipping fee")
        if fee < 0:
            raise HTTPException(400, "Shipping fee cannot be negative")
        cfg["shipping_fee"] = str(fee)
    save_tenant_setting(db, tenant.id, "commerce_settings", cfg)
    db.commit()
    return {
        "saved": True,
        "cod_enabled": bool(cfg.get("cod_enabled", settings.COD_ENABLED)),
        "shipping_fee": str(money(cfg.get("shipping_fee", settings.DEFAULT_SHIPPING_FEE))),
    }


@router.get("/admin/convertible-users")
def storefront_convertible_users(
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """List existing standalone customer/staff accounts eligible for retailer conversion."""
    rows = db.execute(
        select(User, Role.code)
        .join(Role, Role.id == User.role_id)
        .where(
            Role.code.in_(("customer", "end_user", "staff")),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            User.tenant_id.is_(None),
            or_(User.retailer_id.is_(None), User.retailer_id == User.id),
            User.parent_user_id.is_(None),
            ~select(Tenant.id).where(Tenant.owner_user_id == User.id).exists(),
        )
        .order_by(User.full_name, User.email)
        .limit(500)
    ).all()
    return {"items": [
        {"id": account.id, "name": account.full_name, "email": account.email,
         "phone": account.phone, "role": role_code}
        for account, role_code in rows
    ]}


@router.post("/admin/tenants/convert-user", status_code=201)
def storefront_convert_existing_user(
    data: dict,
    request: Request,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Promote an eligible standalone account to retailer without changing its login."""
    account_id = str(data.get("user_id") or "").strip()
    display_name = str(data.get("display_name") or "").strip()
    requested_slug = str(data.get("slug") or display_name).strip().lower()
    custom_domain = str(data.get("custom_domain") or "").strip().lower().rstrip(".") or None
    if len(display_name) < 2 or len(display_name) > 160:
        raise HTTPException(400, "Store name must contain 2 to 160 characters.")
    account = db.scalar(select(User).where(User.id == account_id).with_for_update())
    if not account or not account.is_active or account.deleted_at is not None:
        raise HTTPException(404, "Active account not found.")
    role_code = account.role.code if account.role else ""
    if role_code not in ("customer", "end_user", "staff"):
        raise HTTPException(409, "Only existing standalone customer or staff accounts can be converted.")
    if account.tenant_id or account.parent_user_id or (account.retailer_id and account.retailer_id != account.id):
        raise HTTPException(409, "This account is linked to another retailer. Convert a standalone account instead.")
    if db.scalar(select(Tenant.id).where(Tenant.owner_user_id == account.id)):
        raise HTTPException(409, "This account already owns a retailer workspace.")

    slug_base = re.sub(r"[^a-z0-9]+", "-", requested_slug).strip("-")[:80].strip("-")
    if not slug_base:
        raise HTTPException(400, "Enter a valid store URL slug.")
    slug = unique_tenant_slug(db, slug_base)
    if custom_domain and (len(custom_domain) > 255 or not re.fullmatch(r"(?=.{1,255}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", custom_domain)):
        raise HTTPException(400, "Enter a valid custom domain without https:// or a path.")
    if custom_domain and db.scalar(select(Tenant.id).where(Tenant.custom_domain == custom_domain)):
        raise HTTPException(409, "This custom domain is already assigned to another tenant.")
    admin_role = db.scalar(select(Role).where(Role.code == "admin"))
    if not admin_role:
        raise HTTPException(500, "Retailer administrator role is not configured.")

    previous = {"role": role_code, "tenant_id": account.tenant_id,
                "retailer_id": account.retailer_id, "parent_user_id": account.parent_user_id}
    tenant = Tenant(owner_user_id=account.id, slug=slug, display_name=display_name,
                    custom_domain=custom_domain, status="active")
    db.add(tenant)
    db.flush()
    account.role_id = admin_role.id
    account.tenant_id = tenant.id
    account.retailer_id = account.id
    account.parent_user_id = None
    profile = {"display_name": display_name, "legal_name": display_name,
               "email": account.email, "phone": account.phone or "",
               "currency": "INR", "timezone": "Asia/Kolkata"}
    save_tenant_setting(db, tenant.id, "business_profile", profile)
    save_tenant_setting(db, tenant.id, "business_branding", {"primary_color": "#2456a6"})
    # Revoke refresh sessions so the account must sign in again with its existing credentials.
    for session in db.scalars(select(UserSession).where(
        UserSession.user_id == account.id, UserSession.revoked_at.is_(None)
    )).all():
        session.revoked_at = datetime.now(timezone.utc)
    db.add(AuditLog(
        actor_user_id=user.id, action="tenant.convert_existing_user",
        resource_type="tenant", resource_id=tenant.id,
        before_data=previous,
        after_data={"role": "admin", "tenant_id": tenant.id, "owner_user_id": account.id,
                    "slug": slug, "display_name": display_name},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    return {
        "id": tenant.id, "slug": tenant.slug, "name": tenant.display_name,
        "display_name": tenant.display_name, "custom_domain": tenant.custom_domain,
        "status": tenant.status, "owner_email": account.email,
        "owner_name": account.full_name, "phone": account.phone,
        "store_url": f"/shop/{tenant.slug}", "converted_existing_account": True,
        "existing_login_preserved": True,
    }


@router.post("/admin/tenants", status_code=201)
def storefront_create_tenant(
    data: dict,
    request: Request,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    """Create an isolated retailer tenant and its first retailer administrator."""
    display_name = str(data.get("display_name") or "").strip()
    owner_name = str(data.get("owner_name") or "").strip()
    email = str(data.get("admin_email") or "").strip().lower()
    phone = str(data.get("phone") or "").strip() or None
    password = str(data.get("temporary_password") or "")
    requested_slug = str(data.get("slug") or display_name).strip().lower()
    custom_domain = str(data.get("custom_domain") or "").strip().lower().rstrip(".") or None

    if len(display_name) < 2 or len(display_name) > 160:
        raise HTTPException(400, "Retailer name must contain 2 to 160 characters.")
    if len(owner_name) < 3 or len(owner_name) > 160:
        raise HTTPException(400, "Administrator name must contain 3 to 160 characters.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Enter a valid administrator email address.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists.")
    if not validate_password_strength(password):
        raise HTTPException(400, "Use at least 10 characters with uppercase, lowercase, number and symbol.")
    slug_base = re.sub(r"[^a-z0-9]+", "-", requested_slug).strip("-")[:80].strip("-")
    if not slug_base:
        raise HTTPException(400, "Enter a valid store URL slug.")
    slug = unique_tenant_slug(db, slug_base)
    if custom_domain and (len(custom_domain) > 255 or not re.fullmatch(r"(?=.{1,255}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", custom_domain)):
        raise HTTPException(400, "Enter a valid custom domain without https:// or a path.")
    if custom_domain and db.scalar(select(Tenant.id).where(Tenant.custom_domain == custom_domain)):
        raise HTTPException(409, "This custom domain is already assigned to another tenant.")

    admin_role = db.scalar(select(Role).where(Role.code == "admin"))
    if not admin_role:
        raise HTTPException(500, "Retailer administrator role is not configured.")

    owner = User(
        email=email,
        full_name=owner_name,
        password_hash=hash_password(password),
        role_id=admin_role.id,
        phone=phone,
        is_active=True,
        is_verified=False,
    )
    db.add(owner)
    db.flush()
    tenant = Tenant(
        owner_user_id=owner.id,
        slug=slug,
        display_name=display_name,
        custom_domain=custom_domain,
        status="active",
    )
    db.add(tenant)
    db.flush()
    owner.tenant_id = tenant.id
    owner.retailer_id = owner.id

    save_tenant_setting(db, tenant.id, "business_profile", {
        "display_name": display_name,
        "legal_name": display_name,
        "email": email,
        "phone": phone or "",
        "currency": "INR",
        "timezone": "Asia/Kolkata",
    })
    save_tenant_setting(db, tenant.id, "business_branding", {"primary_color": "#2456a6"})
    db.add(AuditLog(
        actor_user_id=user.id,
        action="tenant.create",
        resource_type="tenant",
        resource_id=tenant.id,
        after_data={"display_name": display_name, "slug": slug, "owner_email": email, "custom_domain": custom_domain},
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    return {
        "id": tenant.id,
        "slug": tenant.slug,
        "name": tenant.display_name,
        "display_name": tenant.display_name,
        "custom_domain": tenant.custom_domain,
        "status": tenant.status,
        "owner_email": owner.email,
        "owner_name": owner.full_name,
        "created_at": tenant.created_at.isoformat() if tenant.created_at else None,
        "admin_verification_required": True,
        "store_url": f"/shop/{tenant.slug}",
    }



@router.patch("/admin/tenants/{tenant_id}/account")
def set_retailer_account_enabled(tenant_id: str, data: dict, request: Request, user: User = Depends(allow_roles("super_admin")), db: Session = Depends(get_db)):
    """Enable/disable all retailer workspace accounts without deleting business history."""
    if set(data) != {"enabled"} or not isinstance(data.get("enabled"), bool):
        raise HTTPException(400, "Provide enabled as true or false.")
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Retailer tenant not found.")
    enabled = data["enabled"]
    before = {"account_enabled": bool(tenant.account_enabled)}
    tenant.account_enabled = enabled
    retailer_users = db.scalars(select(User).where(
        or_(User.id == tenant.owner_user_id, User.tenant_id == tenant.id, User.retailer_id == tenant.owner_user_id)
    )).all()
    user_ids = [row.id for row in retailer_users]
    if not enabled and user_ids:
        now = datetime.now(timezone.utc)
        sessions = db.scalars(select(UserSession).where(
            UserSession.user_id.in_(user_ids), UserSession.revoked_at.is_(None), UserSession.ended_at.is_(None)
        )).all()
        for session in sessions:
            session.revoked_at = now
            session.ended_at = now
    db.add(AuditLog(actor_user_id=user.id, action="tenant.account_enabled" if enabled else "tenant.account_disabled",
        resource_type="tenant", resource_id=tenant.id, before_data=before,
        after_data={"account_enabled": enabled, "affected_workspace_users": len(user_ids)},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"tenant_id": tenant.id, "account_enabled": bool(tenant.account_enabled),
        "affected_workspace_users": len(user_ids)}

@router.patch("/admin/tenants/{tenant_id}/marketplace")
def update_tenant_marketplace_visibility(tenant_id: str, data: dict, request: Request,
    user: User = Depends(allow_roles("super_admin")), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, tenant_id)
    if not tenant or tenant.deleted_at:
        raise HTTPException(404, "Active retailer tenant not found.")
    allowed = {"marketplace_visible", "marketplace_featured", "marketplace_subscription_exempt", "products_subscription_exempt"}
    if set(data) - allowed or not data:
        raise HTTPException(400, "Only marketplace visibility, featured placement and subscription exemption can be changed.")
    before = {"marketplace_visible": tenant.marketplace_visible, "marketplace_featured": tenant.marketplace_featured,
              "marketplace_subscription_exempt": tenant.marketplace_subscription_exempt,
              "products_subscription_exempt": tenant.products_subscription_exempt}
    if "marketplace_visible" in data:
        tenant.marketplace_visible = bool(data["marketplace_visible"])
    if "marketplace_featured" in data:
        tenant.marketplace_featured = bool(data["marketplace_featured"])
        if tenant.marketplace_featured:
            tenant.marketplace_visible = True
    if "marketplace_subscription_exempt" in data:
        tenant.marketplace_subscription_exempt = bool(data["marketplace_subscription_exempt"])
    if "products_subscription_exempt" in data:
        tenant.products_subscription_exempt = bool(data["products_subscription_exempt"])
    db.add(AuditLog(actor_user_id=user.id, action="tenant.marketplace_curation", resource_type="tenant",
        resource_id=tenant.id, before_data=before,
        after_data={"marketplace_visible": tenant.marketplace_visible, "marketplace_featured": tenant.marketplace_featured,
                    "marketplace_subscription_exempt": tenant.marketplace_subscription_exempt,
                    "products_subscription_exempt": tenant.products_subscription_exempt},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"id": tenant.id, "marketplace_visible": tenant.marketplace_visible,
            "marketplace_featured": tenant.marketplace_featured,
            "marketplace_subscription_exempt": tenant.marketplace_subscription_exempt,
            "products_subscription_exempt": tenant.products_subscription_exempt}


@router.post("/admin/tenants/{tenant_id}/soft-delete")
def soft_delete_tenant(tenant_id: str, request: Request,
    user: User = Depends(allow_roles("super_admin")), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(404, "Retailer tenant not found.")
    if tenant.deleted_at:
        return {"deleted": True, "already_deleted": True}
    now = datetime.now(timezone.utc)
    tenant.status_before_delete = tenant.status
    tenant.status = "suspended"
    tenant.marketplace_visible = False
    tenant.marketplace_featured = False
    tenant.deleted_at = now
    tenant.deleted_by = user.id
    owner = db.get(User, tenant.owner_user_id)
    if owner:
        for session in db.scalars(select(UserSession).where(UserSession.user_id == owner.id, UserSession.revoked_at.is_(None))).all():
            session.revoked_at = now
            session.ended_at = now
    db.add(AuditLog(actor_user_id=user.id, action="tenant.soft_delete", resource_type="tenant",
        resource_id=tenant.id, before_data={"status": tenant.status_before_delete},
        after_data={"deleted_at": now.isoformat(), "status": tenant.status},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"deleted": True, "permanent": False, "message": "Retailer hidden and soft-deleted. Orders and catalogue history are retained."}


@router.post("/admin/tenants/{tenant_id}/restore")
def restore_tenant(tenant_id: str, request: Request,
    user: User = Depends(allow_roles("super_admin")), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, tenant_id)
    if not tenant or not tenant.deleted_at:
        raise HTTPException(404, "Deleted retailer tenant not found.")
    previous = tenant.status_before_delete or "active"
    tenant.status = previous if previous in ("active", "suspended") else "active"
    tenant.deleted_at = None
    tenant.deleted_by = None
    tenant.status_before_delete = None
    db.add(AuditLog(actor_user_id=user.id, action="tenant.restore", resource_type="tenant",
        resource_id=tenant.id, after_data={"status": tenant.status},
        ip_address=request.client.host if request.client else None))
    db.commit()
    return {"restored": True, "status": tenant.status, "marketplace_visible": tenant.marketplace_visible}


@lru_cache(maxsize=256)
def understand_marketplace_query(query: str):
    fallback = {"terms": [x.lower() for x in re.findall(r"[a-z0-9]+", query) if len(x) > 1],
        "category": None, "brand": None, "village": None, "city": None, "state": None, "country": None, "pincode": None}
    if not settings.OPENAI_API_KEY or not query.strip():
        return fallback
    try:
        client = OpenAI(api_key=settings.OPENAI_API_KEY, timeout=4.0, max_retries=0)
        response = client.chat.completions.create(
            model=settings.MARKETPLACE_SEARCH_MODEL,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": "Convert marketplace shopping or service searches into JSON only. Extract useful product/service search terms and explicit brand, category and location filters. Understand colloquial English and Indian local shopping phrases. Never invent a location or brand. Schema: {terms: string[], category: string|null, brand: string|null, village: string|null, city: string|null, state: string|null, country: string|null, pincode: string|null}. Keep terms to at most 8 concise search terms; include useful synonyms."},
                {"role": "user", "content": query[:500]},
            ],
        )
        parsed = json.loads(response.choices[0].message.content or "{}")
        terms = parsed.get("terms")
        if not isinstance(terms, list):
            return fallback
        fallback["terms"] = [str(x).strip().lower() for x in terms[:8] if str(x).strip()]
        for key in ("category", "brand", "village", "city", "state", "country", "pincode"):
            value = parsed.get(key)
            fallback[key] = str(value).strip() if value else None
        return fallback
    except Exception:
        return fallback


@router.get("/marketplace")
def public_marketplace(request: Request, q: str | None = None, listing_type: str = "all",
    category: str | None = None, brand: str | None = None, village: str | None = None,
    city: str | None = None, state: str | None = None, country: str | None = None,
    pincode: str | None = None, db: Session = Depends(get_db)):
    """Public discovery feed: curated stores and safe product/service previews only."""
    listing_type = (listing_type or "all").strip().lower()
    if listing_type not in ("all", "products", "services"):
        raise HTTPException(400, "Invalid listing type.")
    # A retailer must be explicitly curated and exempt or subscribed for at least
    # one listing category. Product and service visibility is checked independently below.
    active_listing_types = (
        select(MarketplaceListingSubscription.tenant_id, MarketplaceListingSubscription.listing_type)
        .join(Tenant, Tenant.id == MarketplaceListingSubscription.tenant_id)
        .where(
            MarketplaceListingSubscription.status == "active",
            Tenant.status == "active",
            Tenant.deleted_at.is_(None),
            Tenant.marketplace_visible.is_(True),
        )
    )
    paid_by_tenant = {}
    for tenant_id, kind in db.execute(active_listing_types).all():
        paid_by_tenant.setdefault(tenant_id, set()).add(kind)

    tenants = db.scalars(select(Tenant).where(Tenant.status == "active", Tenant.deleted_at.is_(None),
        Tenant.marketplace_visible.is_(True),
        or_(Tenant.marketplace_subscription_exempt.is_(True),
            Tenant.id.in_(select(MarketplaceListingSubscription.tenant_id).where(
                MarketplaceListingSubscription.status == "active"))))
        .order_by(Tenant.marketplace_featured.desc(), Tenant.display_name)).all()
    intent = understand_marketplace_query((q or "").strip()) if q else {"terms": [], "category": None, "brand": None, "village": None, "city": None, "state": None, "country": None, "pincode": None}
    tokens = intent["terms"]
    brand_filter = brand or intent.get("brand")
    category_filter = category or intent.get("category")
    village = village or intent.get("village")
    city = city or intent.get("city")
    state = state or intent.get("state")
    country = country or intent.get("country")
    pincode = pincode or intent.get("pincode")
    products_out, services_out, stores_out = [], [], []
    categories_out = {"products": set(), "services": set()}
    locations = set()

    def matches_location(profile):
        for key, wanted in (("village", village), ("city", city), ("state", state), ("country", country), ("pincode", pincode)):
            if wanted and str(profile.get(key) or "").strip().lower() != wanted.strip().lower():
                return False
        return True

    for tenant in tenants:
        profile = tenant_setting(db, tenant.id, "business_profile", {})
        branding = tenant_setting(db, tenant.id, "business_branding", {})
        profile = profile if isinstance(profile, dict) else {}
        location = {"village": profile.get("village") or profile.get("town_village") or "",
            "city": profile.get("city") or "", "state": profile.get("state") or "",
            "country": profile.get("country") or "India", "pincode": profile.get("pincode") or profile.get("postal_code") or ""}
        if not matches_location(location):
            continue
        locations.add(tuple(str(location[k]) for k in ("village", "city", "state", "country", "pincode")))
        stores_out.append({"id": tenant.id, "slug": tenant.slug,
            "name": profile.get("display_name") or tenant.display_name, "logo_url": branding.get("logo_url"),
            "cover_url": branding.get("cover_image_url") or profile.get("cover_image_url"),
            "primary_color": branding.get("primary_color") or "#2456a6",
            "featured": bool(tenant.marketplace_featured), "location": location,
            "tagline": profile.get("tagline") or ""})
        if listing_type in ("all", "products") and (tenant.marketplace_subscription_exempt or "products" in paid_by_tenant.get(tenant.id, set())):
            rows = db.scalars(select(Product).where(storefront_product_tenant_scope(tenant.id, tenant.owner_user_id),
                Product.is_archived.is_(False), Product.is_published.is_(True), Product.status == "approved")
                .order_by(Product.created_at.desc()).limit(100)).all()
            for product in rows:
                cat = db.get(Category, product.category_id) if product.category_id else None
                cat_name = cat.name if cat else "Products"
                categories_out["products"].add(cat_name)
                image_row = db.scalar(select(ProductImage).where(ProductImage.product_id == product.id)
                    .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order).limit(1))
                haystack = " ".join((product.name or "", product.brand or "", product.description or "",
                    cat_name, tenant.display_name, location["village"], location["city"], location["state"])).lower()
                if brand_filter and brand_filter.strip().lower() not in (product.brand or "").lower(): continue
                if category_filter and category_filter.strip().lower() not in cat_name.lower(): continue
                if tokens and not any(token in haystack for token in tokens): continue
                products_out.append({"id": product.id, "name": product.name, "brand": product.brand or "",
                    "category": cat_name, "price": str(product.discount_price or product.selling_price),
                    "currency": product.currency or "INR", "image_url": image_row.image_url if image_row else None,
                    "store": {"name": tenant.display_name, "slug": tenant.slug}, "location": location,
                    "tryon_available": bool(product.vto_eligible and vto_category_allowed(cat))})
        if listing_type in ("all", "services") and (tenant.marketplace_subscription_exempt or "services" in paid_by_tenant.get(tenant.id, set())):
            services = db.scalars(select(ServiceListing).where(ServiceListing.tenant_id == tenant.id,
                ServiceListing.status == "published").order_by(ServiceListing.created_at.desc()).limit(100)).all()
            for service in services:
                cat = db.get(Category, service.category_id) if service.category_id else None
                cat_name = cat.name if cat else "Services"
                categories_out["services"].add(cat_name)
                haystack = " ".join((service.name or "", service.description or "", cat_name, tenant.display_name,
                    location["village"], location["city"], location["state"])).lower()
                if category_filter and category_filter.strip().lower() not in cat_name.lower(): continue
                if tokens and not any(token in haystack for token in tokens): continue
                services_out.append({"id": service.id, "name": service.name, "category": cat_name,
                    "pricing_mode": service.pricing_mode, "price": str(service.price) if service.price is not None else None,
                    "currency": service.currency or "INR", "image_url": (service.images or [None])[0],
                    "store": {"name": tenant.display_name, "slug": tenant.slug}, "location": location})
    return {"stores": stores_out, "featured_stores": [x for x in stores_out if x["featured"]],
        "products": products_out[:120], "services": services_out[:120],
        "categories": {"products": sorted(categories_out["products"]), "services": sorted(categories_out["services"])},
        "locations": [{"village":x[0],"city":x[1],"state":x[2],"country":x[3],"pincode":x[4]} for x in sorted(locations)],
        "filters": {"q": q or "", "listing_type": listing_type, "category": category_filter or "", "brand": brand_filter or "", "village": village or "", "city": city or "", "state": state or "", "country": country or "", "pincode": pincode or "", "search_mode": "ai" if settings.OPENAI_API_KEY and q else "keyword"},
        "details_require_login": True}
