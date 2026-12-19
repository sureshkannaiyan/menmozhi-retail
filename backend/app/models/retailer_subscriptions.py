from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Boolean, ForeignKey, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid():
    return str(uuid.uuid4())

def now():
    return datetime.now(timezone.utc)


class RetailerSubscriptionPlan(Base):
    __tablename__ = "retailer_subscription_plans"
    __table_args__ = (UniqueConstraint("code", name="uq_retailer_subscription_plan_code"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    monthly_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    quarterly_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    half_yearly_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    yearly_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=18)
    yearly_discount_percent: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=5)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class RetailerSubscription(Base):
    __tablename__ = "retailer_subscriptions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("retailer_subscription_plans.id"), index=True)
    plan_code: Mapped[str] = mapped_column(String(20), nullable=False)
    billing_period: Mapped[str] = mapped_column(String(12), nullable=False)
    base_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=18)
    gst_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    razorpay_plan_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    razorpay_subscription_id: Mapped[str | None] = mapped_column(String(120), unique=True, index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="created", index=True)
    current_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_charge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class RetailerSubscriptionInvoice(Base):
    __tablename__ = "retailer_subscription_invoices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    subscription_id: Mapped[str] = mapped_column(ForeignKey("retailer_subscriptions.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    billing_period: Mapped[str] = mapped_column(String(12), nullable=False)
    subtotal: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    gst_rate: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    gst_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="unpaid", index=True)
    razorpay_payment_id: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    receipt_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
