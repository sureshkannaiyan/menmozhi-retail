from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, func, desc
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.api.deps import current_user, allow_roles
from app.models import User, AuditLog
from app.models.services import ServiceListing, ServiceBooking
from app.models.service_reviews import ServiceReview

router = APIRouter(prefix="/reviews", tags=["service reviews"])

def clean_review(data):
    if not isinstance(data, dict):
        raise HTTPException(422, "Review data must be an object")
    rating = data.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        raise HTTPException(422, "Rating must be a whole number from 1 to 5")
    comment = data.get("comment")
    if not isinstance(comment, str):
        raise HTTPException(422, "Comment is required")
    comment = comment.strip()
    if not 3 <= len(comment) <= 3000:
        raise HTTPException(422, "Comment must contain 3 to 3,000 characters")
    return rating, comment

def review_payload(row, customer_name=None):
    return {
        "id": row.id, "service_id": row.service_id, "booking_id": row.booking_id,
        "customer_id": row.customer_id, "customer_name": customer_name or "Customer",
        "rating": row.rating, "comment": row.comment, "verified_booking": True,
        "is_visible": row.is_visible, "is_reported": row.is_reported, "report_count": row.report_count, "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }

def public_service(db, service_id):
    service = db.get(ServiceListing, service_id)
    if not service or service.status != "published":
        raise HTTPException(404, "Service not found")
    return service

@router.get("/services/{service_id}")
def list_service_reviews(
    service_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    public_service(db, service_id)
    base = select(ServiceReview).where(
        ServiceReview.service_id == service_id,
        ServiceReview.is_visible.is_(True),
        ServiceReview.is_deleted.is_(False),
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    average = db.scalar(select(func.avg(ServiceReview.rating)).where(
        ServiceReview.service_id == service_id,
        ServiceReview.is_visible.is_(True),
        ServiceReview.is_deleted.is_(False),
    ))
    counts = {
        int(rating): int(count)
        for rating, count in db.execute(
            select(ServiceReview.rating, func.count()).where(
                ServiceReview.service_id == service_id,
                ServiceReview.is_visible.is_(True),
                ServiceReview.is_deleted.is_(False),
            ).group_by(ServiceReview.rating)
        ).all()
    }
    rows = db.scalars(base.order_by(desc(ServiceReview.created_at))
        .offset((page - 1) * page_size).limit(page_size)).all()
    names = {
        user.id: user.full_name
        for user in db.scalars(select(User).where(User.id.in_([r.customer_id for r in rows]))).all()
    } if rows else {}
    return {
        "items": [review_payload(row, names.get(row.customer_id)) for row in rows],
        "total": total, "page": page, "page_size": page_size,
        "average_rating": round(float(average or 0), 2),
        "rating_counts": {str(i): counts.get(i, 0) for i in range(1, 6)},
    }

@router.get("/services/{service_id}/mine")
def my_service_reviews(
    service_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code != "customer":
        raise HTTPException(403, "Customer account required")
    rows = db.scalars(select(ServiceReview).where(
        ServiceReview.service_id == service_id,
        ServiceReview.customer_id == user.id,
        ServiceReview.is_deleted.is_(False),
    ).order_by(desc(ServiceReview.created_at))).all()
    return [review_payload(row, user.full_name) for row in rows]

@router.post("/services/{service_id}", status_code=201)
def create_service_review(
    service_id: str,
    data: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code != "customer":
        raise HTTPException(403, "Only customer accounts can submit service reviews")
    service = public_service(db, service_id)
    rating, comment = clean_review(data)
    booking_id = str(data.get("booking_id") or "").strip()
    if not booking_id:
        raise HTTPException(422, "A completed service booking is required")
    booking = db.scalar(select(ServiceBooking).where(
        ServiceBooking.id == booking_id,
        ServiceBooking.service_id == service.id,
        ServiceBooking.tenant_id == service.tenant_id,
        ServiceBooking.customer_id == user.id,
        ServiceBooking.status == "completed",
    ))
    if not booking:
        raise HTTPException(403, "Only customers with a completed booking can review this service")
    existing = db.scalar(select(ServiceReview).where(ServiceReview.booking_id == booking.id))
    if existing:
        raise HTTPException(409, "This booking has already been reviewed")
    row = ServiceReview(
        service_id=service.id, booking_id=booking.id, customer_id=user.id,
        tenant_id=service.tenant_id, rating=rating, comment=comment,
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(409, "This booking has already been reviewed")
    db.refresh(row)
    return review_payload(row, user.full_name)

@router.put("/{review_id}")
def update_own_service_review(
    review_id: str,
    data: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code != "customer":
        raise HTTPException(403, "Customer account required")
    row = db.get(ServiceReview, review_id)
    if not row or row.customer_id != user.id or row.is_deleted:
        raise HTTPException(404, "Review not found")
    rating, comment = clean_review(data)
    row.rating, row.comment = rating, comment
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return review_payload(row, user.full_name)

@router.delete("/{review_id}", status_code=204)
def delete_own_service_review(
    review_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if user.role.code != "customer":
        raise HTTPException(403, "Customer account required")
    row = db.get(ServiceReview, review_id)
    if not row or row.customer_id != user.id or row.is_deleted:
        raise HTTPException(404, "Review not found")
    row.is_deleted = True
    row.is_visible = False
    row.updated_at = datetime.now(timezone.utc)
    db.commit()

@router.post("/{review_id}/report")
def report_service_review(
    review_id: str,
    data: dict,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = db.get(ServiceReview, review_id)
    if not row or row.is_deleted or not row.is_visible:
        raise HTTPException(404, "Review not found")
    reason = str(data.get("reason") or "").strip()
    if len(reason) < 3 or len(reason) > 500:
        raise HTTPException(422, "Please provide a report reason between 3 and 500 characters")
    already_reported = db.scalar(select(AuditLog.id).where(
        AuditLog.actor_user_id == user.id,
        AuditLog.action == "service_review.report",
        AuditLog.resource_id == row.id,
    ))
    if already_reported:
        raise HTTPException(409, "You have already reported this review.")
    row.is_reported = True
    row.report_reason = reason[:500]
    row.report_count = (row.report_count or 0) + 1
    db.add(AuditLog(
        actor_user_id=user.id, action="service_review.report",
        resource_type="service_review", resource_id=row.id,
        reason=reason,
    ))
    db.commit()
    return {"reported": True}

@router.get("/admin/services")
def admin_service_reviews(
    q: str | None = None,
    visibility: str = "all",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    query = select(ServiceReview, User.full_name, ServiceListing.name).join(
        User, User.id == ServiceReview.customer_id
    ).join(ServiceListing, ServiceListing.id == ServiceReview.service_id)
    if visibility == "visible":
        query = query.where(ServiceReview.is_visible.is_(True), ServiceReview.is_deleted.is_(False))
    elif visibility == "hidden":
        query = query.where(ServiceReview.is_visible.is_(False), ServiceReview.is_deleted.is_(False))
    elif visibility == "deleted":
        query = query.where(ServiceReview.is_deleted.is_(True))
    elif visibility == "reported":
        query = query.where(ServiceReview.is_reported.is_(True), ServiceReview.is_deleted.is_(False))
    if q:
        query = query.where(
            ServiceListing.name.ilike(f"%{q}%") |
            User.full_name.ilike(f"%{q}%") |
            ServiceReview.comment.ilike(f"%{q}%")
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(desc(ServiceReview.created_at))
        .offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [
            dict(**review_payload(row[0], row[1]), service_name=row[2],
                 moderation_note=row[0].moderation_note)
            for row in rows
        ],
        "total": total, "page": page, "page_size": page_size,
    }

@router.patch("/admin/services/{review_id}")
def moderate_service_review(
    review_id: str,
    data: dict,
    request: Request,
    user: User = Depends(allow_roles("super_admin")),
    db: Session = Depends(get_db),
):
    row = db.get(ServiceReview, review_id)
    if not row:
        raise HTTPException(404, "Review not found")
    allowed = {"rating", "comment", "is_visible", "is_deleted", "moderation_note", "is_reported"}
    if set(data) - allowed:
        raise HTTPException(400, "Unsupported moderation fields")
    before = {
        "rating": row.rating, "comment": row.comment,
        "is_visible": row.is_visible, "is_deleted": row.is_deleted,
        "moderation_note": row.moderation_note, "is_reported": row.is_reported,
        "report_reason": row.report_reason, "report_count": row.report_count,
    }
    if "rating" in data:
        rating = data["rating"]
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise HTTPException(422, "Rating must be from 1 to 5")
        row.rating = rating
    if "comment" in data:
        comment = data["comment"]
        if not isinstance(comment, str) or not 3 <= len(comment.strip()) <= 3000:
            raise HTTPException(422, "Comment must contain 3 to 3,000 characters")
        row.comment = comment.strip()
    for field in ("is_visible", "is_deleted"):
        if field in data:
            if not isinstance(data[field], bool):
                raise HTTPException(422, f"{field} must be boolean")
            setattr(row, field, data[field])
    if row.is_deleted:
        row.is_visible = False
    if "moderation_note" in data:
        row.moderation_note = (str(data["moderation_note"]).strip() or None)[:500]
    if "is_reported" in data:\n        if not isinstance(data["is_reported"], bool):\n            raise HTTPException(422, "is_reported must be boolean")\n        row.is_reported = data["is_reported"]\n        if not row.is_reported:\n            row.report_reason = None\n    if "is_reported" in data:
        if not isinstance(data["is_reported"], bool):
            raise HTTPException(422, "is_reported must be boolean")
        row.is_reported = data["is_reported"]
        if not row.is_reported:
            row.report_reason = None
    row.moderated_by = user.id
    row.updated_at = datetime.now(timezone.utc)
    after = {
        "rating": row.rating, "comment": row.comment,
        "is_visible": row.is_visible, "is_deleted": row.is_deleted,
        "moderation_note": row.moderation_note, "is_reported": row.is_reported,
        "report_reason": row.report_reason, "report_count": row.report_count,
    }
    db.add(AuditLog(
        actor_user_id=user.id, action="service_review.moderate",
        resource_type="service_review", resource_id=row.id,
        before_data=before, after_data=after, reason=row.moderation_note,
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    db.refresh(row)
    customer = db.get(User, row.customer_id)
    return dict(**review_payload(row, customer.full_name if customer else None),
                moderation_note=row.moderation_note)
