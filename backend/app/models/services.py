import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Integer, Boolean, ForeignKey, Numeric, Text, JSON, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class ServiceListing(Base):
    __tablename__ = "service_listings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"), index=True)
    provider_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(220), index=True)
    slug: Mapped[str] = mapped_column(String(240), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    service_type: Mapped[str] = mapped_column(String(30), default="appointment")
    pricing_mode: Mapped[str] = mapped_column(String(30), default="fixed")
    price: Mapped[float | None] = mapped_column(Numeric(14,2))
    offer_price: Mapped[float | None] = mapped_column(Numeric(14,2), nullable=True)
    offer_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    offer_starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    offer_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    location_mode: Mapped[str] = mapped_column(String(30), default="at_provider")
    location_text: Mapped[str | None] = mapped_column(String(500))
    contact_phone: Mapped[str | None] = mapped_column(String(30))
    images: Mapped[list] = mapped_column(JSON, default=list)
    availability: Mapped[dict] = mapped_column(JSON, default=dict)
    booking_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    vto_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (
        Index("uq_service_listings_tenant_slug", "tenant_id", "slug", unique=True),
        Index("ix_service_listings_tenant_status", "tenant_id", "status"),
    )

class ServiceBooking(Base):
    __tablename__ = "service_bookings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    booking_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[str] = mapped_column(ForeignKey("service_listings.id", ondelete="CASCADE"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    guest_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    guest_email: Mapped[str | None] = mapped_column(String(254), nullable=True, index=True)
    guest_phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    guest_access_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    guest_access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="requested", index=True)
    payment_status: Mapped[str] = mapped_column(String(30), default="pending")
    quoted_price: Mapped[float | None] = mapped_column(Numeric(14,2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    customer_note: Mapped[str | None] = mapped_column(Text)
    service_address: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (Index("ix_service_bookings_tenant_start", "tenant_id", "starts_at"),)
