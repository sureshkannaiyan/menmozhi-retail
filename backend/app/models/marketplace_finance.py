from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Boolean, ForeignKey, Text, Numeric, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)


class MarketplaceSellerProfile(Base):
    __tablename__ = "marketplace_seller_profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), unique=True, index=True)
    legal_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    gst_registered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True, index=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str] = mapped_column(String(100), default="India", nullable=False)
    bank_details_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    bank_account_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    bank_account_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    office_address: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bank_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MarketplaceListingSubscription(Base):
    __tablename__ = "marketplace_listing_subscriptions"
    __table_args__ = (UniqueConstraint("tenant_id", "listing_type", name="uq_marketplace_listing_tenant_type"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    listing_type: Mapped[str] = mapped_column(String(20), default="services", nullable=False, index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    razorpay_plan_id: Mapped[str] = mapped_column(String(120))
    razorpay_subscription_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="created", index=True)
    annual_fee: Mapped[float] = mapped_column(Numeric(12, 2), default=99)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=18)
    gst_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=17.82)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=116.82)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    current_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_charge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MarketplaceSellerLedger(Base):
    __tablename__ = "marketplace_seller_ledger"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("retail_orders.id", ondelete="CASCADE"), unique=True, index=True)
    gross_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    platform_commission_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=15)
    platform_commission: Mapped[float] = mapped_column(Numeric(14, 2))
    seller_payable: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(24), default="payable", index=True)
    settlement_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MarketplaceSettlement(Base):
    __tablename__ = "marketplace_settlements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    reference: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), default="paid")
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MarketplaceListingPricing(Base):
    __tablename__ = "marketplace_listing_pricing"
    listing_type: Mapped[str] = mapped_column(String(20), primary_key=True)
    fee: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=18, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
