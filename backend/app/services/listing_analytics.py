"""Privacy-conscious public listing view tracking shared by product and service APIs."""
from datetime import datetime, timedelta, timezone
import hashlib

from sqlalchemy import select

from app.models import CommerceActivityEvent


def record_listing_view(db, request, user, tenant, listing_type, listing_id, listing_name,
                        product_id=None, unit_price=None, currency="INR"):
    """Record a deduplicated listing view; never count Super Admin or the provider's own visits."""
    if not tenant or (user and user.role.code == "super_admin"):
        return
    if user and (user.id == tenant.owner_user_id or getattr(user, "tenant_id", None) == tenant.id):
        return

    if user:
        visitor_key = "user:" + str(user.id)
    else:
        ip = request.client.host if request.client else "unknown"
        agent = request.headers.get("user-agent", "")[:400]
        visitor_key = "anon:" + ip + "|" + agent
    visitor_hash = hashlib.sha256(visitor_key.encode("utf-8")).hexdigest()

    now = datetime.now(timezone.utc)
    recent = db.scalars(select(CommerceActivityEvent).where(
        CommerceActivityEvent.tenant_id == tenant.id,
        CommerceActivityEvent.event_type == "listing_viewed",
        CommerceActivityEvent.created_at >= now - timedelta(hours=24),
    )).all()
    for event in recent:
        extra = event.extra_data or {}
        if (extra.get("listing_type") == listing_type
                and extra.get("listing_id") == str(listing_id)
                and extra.get("visitor_hash") == visitor_hash):
            return

    db.add(CommerceActivityEvent(
        user_id=user.id if user and user.role.code == "customer" else None,
        tenant_id=tenant.id,
        event_type="listing_viewed",
        product_id=product_id,
        product_name=str(listing_name or "Listing")[:220],
        unit_price=unit_price,
        currency=currency or "INR",
        extra_data={
            "listing_type": listing_type,
            "listing_id": str(listing_id),
            "visitor_hash": visitor_hash,
        },
    ))
    db.commit()
