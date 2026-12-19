"""Cross-tenant public marketplace feed for the Menmozhi home page.

Only active, marketplace-visible retailers with an active listing subscription
are discoverable. The feed contains safe listing previews; full product/service
details remain on the retailer storefront.
"""
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
from functools import lru_cache
from openai import OpenAI
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, or_, and_, func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import settings
from app.models import Tenant, Category, Branch
from app.models.catalog import Product, ProductImage, Inventory
from app.models.services import ServiceListing
from app.models.service_reviews import ServiceReview
from app.models.marketplace_finance import MarketplaceListingSubscription
from app.services.tenancy import tenant_setting
from app.services.vto_eligibility import vto_category_allowed

router = APIRouter(prefix="/marketplace", tags=["marketplace-home"])

@lru_cache(maxsize=256)
def understand_marketplace_query(query: str):
    fallback = {"terms": [x.lower() for x in re.findall(r"[a-z0-9]+", query) if len(x) > 1], "category": None, "brand": None}
    if not settings.OPENAI_API_KEY or not query.strip():
        return fallback
    try:
        client = OpenAI(api_key=settings.OPENAI_API_KEY, timeout=5.0, max_retries=0)
        response = client.chat.completions.create(
            model=settings.MARKETPLACE_SEARCH_MODEL, temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": "Interpret a customer's product or service search for an Indian retail marketplace. Return JSON only with schema {terms: string[], category: string|null, brand: string|null}. Expand colloquial phrases into concise useful synonyms, preserve product names and intent, do not invent brands. At most 8 terms."},
                {"role": "user", "content": query[:500]},
            ],
        )
        parsed = json.loads(response.choices[0].message.content or "{}")
        terms = parsed.get("terms")
        if not isinstance(terms, list): return fallback
        fallback["terms"] = [str(x).strip().lower() for x in terms[:8] if str(x).strip()]
        fallback["category"] = str(parsed.get("category") or "").strip().lower() or None
        fallback["brand"] = str(parsed.get("brand") or "").strip().lower() or None
        return fallback
    except Exception:
        return fallback



@router.get("/home-feed")
def marketplace_home_feed(
    q: str | None = None,
    listing_type: str = "all",
    category: str | None = None,
    brand: str | None = None,
    village: str | None = None,
    city: str | None = None,
    state: str | None = None,
    country: str | None = None,
    pincode: str | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    availability: str | None = None,
    discount_only: bool = False,
    virtual_tryon: bool = False,
    page: int = 1,
    page_size: int = 24,
    db: Session = Depends(get_db),
):
    """Return newest eligible products and services across all visible retailers."""
    listing_type = (listing_type or "all").strip().lower()
    if listing_type not in ("all", "products", "services"):
        raise HTTPException(400, "Invalid listing type.")
    page = max(1, page)
    page_size = min(60, max(1, page_size))
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(400, "Minimum price cannot exceed maximum price.")
    if availability not in (None, "", "in_stock", "out_of_stock"):
        raise HTTPException(400, "Invalid availability filter.")
    search_intent = understand_marketplace_query((q or "").strip()) if q else {"terms": [], "category": None, "brand": None}
    search_terms = search_intent["terms"]
    category_filter = (category or search_intent.get("category") or "").strip().lower()
    brand_filter = (brand or search_intent.get("brand") or "").strip().lower()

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

    tenants = db.scalars(
        select(Tenant).where(
            Tenant.status == "active",
            Tenant.account_enabled.is_(True),
            Tenant.deleted_at.is_(None),
            Tenant.marketplace_visible.is_(True),
            or_(
                Tenant.marketplace_subscription_exempt.is_(True),
                Tenant.products_subscription_exempt.is_(True),
                Tenant.id.in_(select(MarketplaceListingSubscription.tenant_id).where(
                    MarketplaceListingSubscription.status == "active"
                )),
            ),
        ).order_by(Tenant.display_name.asc(), Tenant.id.asc())
    ).all()

    product_rows = []
    service_rows = []
    stores = []
    categories = {"products": set(), "services": set()}
    locations = set()

    for tenant in tenants:
        profile = tenant_setting(db, tenant.id, "business_profile", {})
        branding = tenant_setting(db, tenant.id, "business_branding", {})
        profile = profile if isinstance(profile, dict) else {}
        branding = branding if isinstance(branding, dict) else {}
        location = {
            "village": profile.get("village") or profile.get("town_village") or "",
            "city": profile.get("city") or "",
            "state": profile.get("state") or "",
            "country": profile.get("country") or "India",
            "pincode": profile.get("pincode") or profile.get("postal_code") or "",
        }
        wanted_location = (("village", village), ("city", city), ("state", state),
                           ("country", country), ("pincode", pincode))
        if any(wanted and str(location[key]).strip().lower() != wanted.strip().lower()
               for key, wanted in wanted_location):
            continue
        locations.add(tuple(str(location[k]) for k in ("village", "city", "state", "country", "pincode")))
        store_name = profile.get("display_name") or tenant.display_name
        store = {
            "id": tenant.id, "slug": tenant.slug, "name": store_name,
            "logo_url": branding.get("logo_url"),
            "cover_url": branding.get("cover_image_url") or profile.get("cover_image_url"),
            "primary_color": branding.get("primary_color") or "#2456a6",
            "featured": bool(tenant.marketplace_featured), "location": location,
            "tagline": profile.get("tagline") or "",
        }
        stores.append(store)

        if listing_type in ("all", "products") and (tenant.marketplace_subscription_exempt or tenant.products_subscription_exempt or "products" in paid_by_tenant.get(tenant.id, set())):
            product_query = select(Product).where(
                Product.is_archived.is_(False),
                Product.is_published.is_(True),
                Product.status == "approved",
                or_(
                    Product.tenant_id == tenant.id,
                    and_(Product.tenant_id.is_(None),
                         or_(Product.retailer_id == tenant.owner_user_id,
                             Product.created_by == tenant.owner_user_id)),
                ),
            ).order_by(Product.created_at.desc(), Product.id.desc())
            for product in db.scalars(product_query).all():
                cat = db.get(Category, product.category_id) if product.category_id else None
                cat_name = cat.name if cat else "Products"
                categories["products"].add(cat_name)
                haystack = " ".join((product.name or "", product.brand or "",
                    product.description or "", cat_name, store_name,
                    location["village"], location["city"], location["state"])).lower()
                if brand_filter and brand_filter not in (product.brand or "").lower():
                    continue
                if category_filter and category_filter not in cat_name.lower():
                    continue
                if search_terms and not any(term in haystack for term in search_terms):
                    continue
                image_row = db.scalar(
                    select(ProductImage).where(ProductImage.product_id == product.id)
                    .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order,
                              ProductImage.created_at).limit(1)
                )
                stock_query = select(func.coalesce(func.sum(Inventory.quantity - Inventory.reserved_quantity), 0)).select_from(Inventory).outerjoin(
                    Branch, Branch.id == Inventory.branch_id
                ).where(
                    Inventory.product_id == product.id,
                    or_(
                        Inventory.branch_id.is_(None),
                        and_(Branch.tenant_id == tenant.id, Branch.is_active.is_(True)),
                        and_(Branch.tenant_id.is_(None), Branch.retailer_id == tenant.owner_user_id, Branch.is_active.is_(True)),
                    ),
                )
                available_stock = max(0, int(db.scalar(stock_query) or 0))
                effective_price = product.discount_price if product.discount_price is not None and product.discount_price < product.selling_price else product.selling_price
                if min_price is not None and effective_price < min_price:
                    continue
                if max_price is not None and effective_price > max_price:
                    continue
                if availability == "in_stock" and available_stock <= 0:
                    continue
                if availability == "out_of_stock" and available_stock > 0:
                    continue
                if discount_only and (product.discount_price is None or product.discount_price >= product.selling_price):
                    continue
                if virtual_tryon and not bool(product.vto_eligible and vto_category_allowed(cat)):
                    continue
                product_rows.append({
                    "id": product.id, "name": product.name, "brand": product.brand or "",
                    "category": cat_name,
                     "price": str(product.discount_price or product.selling_price),
                    "original_price": str(product.selling_price),
                    "selling_price": str(product.selling_price),
                    "offer_price": str(product.discount_price) if product.discount_price is not None else None,
                    "offer_percentage": (
                        round((float(product.selling_price) - float(product.discount_price)) * 100 / float(product.selling_price))
                        if product.discount_price is not None and float(product.selling_price or 0) > 0
                        and float(product.discount_price) < float(product.selling_price) else 0
                    ),
                    "currency": product.currency or "INR",
                    "image_url": image_row.image_url if image_row else None,
                    "store": {"id": tenant.id, "name": store_name, "slug": tenant.slug},
                    "location": location,
                    "tryon_available": bool(product.vto_eligible and vto_category_allowed(cat)),
                    "available_stock": available_stock, "in_stock": available_stock > 0,
                    "availability_label": "Available in store" if available_stock > 0 else "Not available in this retailer store",
                    "created_at": product.created_at,
                })

        if listing_type in ("all", "services") and (tenant.marketplace_subscription_exempt or "services" in paid_by_tenant.get(tenant.id, set())):
            service_query = select(ServiceListing).where(
                ServiceListing.tenant_id == tenant.id,
                ServiceListing.status == "published",
            ).order_by(ServiceListing.created_at.desc(), ServiceListing.id.desc())
            for service in db.scalars(service_query).all():
                cat = db.get(Category, service.category_id) if service.category_id else None
                cat_name = cat.name if cat else "Services"
                categories["services"].add(cat_name)
                haystack = " ".join((service.name or "", service.description or "",
                    cat_name, store_name, location["village"], location["city"],
                    location["state"])).lower()
                if category_filter and category_filter not in cat_name.lower():
                    continue
                if search_terms and not any(term in haystack for term in search_terms):
                    continue
                now = datetime.now(timezone.utc)
                offer_start = service.offer_starts_at
                offer_end = service.offer_ends_at
                if offer_start and offer_start.tzinfo is None:
                    offer_start = offer_start.replace(tzinfo=timezone.utc)
                if offer_end and offer_end.tzinfo is None:
                    offer_end = offer_end.replace(tzinfo=timezone.utc)
                listing_offer_active = bool(service.offer_enabled and service.offer_price is not None
                    and service.price is not None and service.offer_price < service.price
                    and (not offer_start or offer_start <= now)
                    and (not offer_end or offer_end >= now))
                offer_active = listing_offer_active
                offer_source = "service" if listing_offer_active else None
                display_price = service.offer_price if listing_offer_active else service.price
                if not listing_offer_active:
                    defaults = tenant_setting(db, tenant.id, "service_offer_defaults", {})
                    defaults = defaults if isinstance(defaults, dict) else {}
                    try:
                        pct = Decimal(str(defaults.get("discount_percentage", "0")))
                        default_start = datetime.fromisoformat(str(defaults["starts_at"]).replace("Z","+00:00")) if defaults.get("starts_at") else None
                        default_end = datetime.fromisoformat(str(defaults["ends_at"]).replace("Z","+00:00")) if defaults.get("ends_at") else None
                        if default_start and default_start.tzinfo is None: default_start = default_start.replace(tzinfo=timezone.utc)
                        if default_end and default_end.tzinfo is None: default_end = default_end.replace(tzinfo=timezone.utc)
                        if (defaults.get("enabled") and Decimal("0.01") <= pct <= Decimal("90")
                            and service.price is not None and service.price > 0
                            and (not default_start or default_start <= now)
                            and (not default_end or default_end >= now)):
                            candidate = (service.price * (Decimal("100")-pct) / Decimal("100")).quantize(Decimal("0.01"))
                            if Decimal("0") < candidate < service.price:
                                display_price = candidate
                                offer_active = True
                                offer_source = "store"
                    except Exception:
                        pass
                if min_price is not None and (display_price is None or display_price < min_price):
                    continue
                if max_price is not None and (display_price is None or display_price > max_price):
                    continue
                if discount_only and not offer_active:
                    continue
                if virtual_tryon and not service.vto_eligible:
                    continue
                review_stats = db.execute(select(func.avg(ServiceReview.rating), func.count(ServiceReview.id)).where(
                    ServiceReview.service_id == service.id,
                    ServiceReview.is_visible.is_(True),
                    ServiceReview.is_deleted.is_(False),
                )).one()
                service_rows.append({
                     "id": service.id, "slug": service.slug, "name": service.name, "category": cat_name,
                    "pricing_mode": service.pricing_mode,
                    "price": str(display_price) if display_price is not None else None,
                    "original_price": str(service.price) if service.price is not None else None,
                    "offer_price": str(display_price) if offer_active else (str(service.offer_price) if service.offer_price is not None else None),
                    "offer_active": offer_active,
                    "offer_source": offer_source,
                    "offer_percentage": round((float(service.price)-float(service.offer_price))*100/float(service.price))
                        if offer_active and float(service.price or 0)>0 else 0,
                    "images": list(service.images or []),
                    "currency": service.currency or "INR",
                    "image_url": (service.images or [None])[0],
                    "store": {"id": tenant.id, "name": store_name, "slug": tenant.slug},
                    "location": location, "created_at": service.created_at,
                })

    product_rows.sort(key=lambda row: (row["created_at"] or 0, row["id"]), reverse=True)
    service_rows.sort(key=lambda row: (row["created_at"] or 0, row["id"]), reverse=True)
    product_total = len(product_rows)
    service_total = len(service_rows)
    start = (page - 1) * page_size
    product_page = product_rows[start:start + page_size]
    service_page = service_rows[start:start + page_size]

    def public_item(item):
        item = dict(item)
        item.pop("created_at", None)
        return item

    return {
        "stores": stores,
        "featured_stores": [store for store in stores if store["featured"]],
        "products": [public_item(item) for item in product_page],
        "services": [public_item(item) for item in service_page],
        "counts": {"products": product_total, "services": service_total},
        "pagination": {
            "page": page, "page_size": page_size,
            "products_pages": (product_total + page_size - 1) // page_size,
            "services_pages": (service_total + page_size - 1) // page_size,
            "products_has_more": start + page_size < product_total,
            "services_has_more": start + page_size < service_total,
        },
        "categories": {
            "products": sorted(categories["products"]),
            "services": sorted(categories["services"]),
        },
        "locations": [
            {"village": item[0], "city": item[1], "state": item[2],
             "country": item[3], "pincode": item[4]}
            for item in sorted(locations)
        ],
        "details_require_login": False,
        "search": {"mode": "semantic" if settings.OPENAI_API_KEY and q else "keyword", "model": settings.MARKETPLACE_SEARCH_MODEL if settings.OPENAI_API_KEY and q else None},
    }
