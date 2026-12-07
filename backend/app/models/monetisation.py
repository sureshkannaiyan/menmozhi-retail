from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Boolean, ForeignKey, Numeric, Integer, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class ClientCreditPackage(Base):
    __tablename__='client_credit_packages'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    code: Mapped[str]=mapped_column(String(60),unique=True,index=True)
    name: Mapped[str]=mapped_column(String(140))
    credits: Mapped[float]=mapped_column(Numeric(14,2))
    price: Mapped[float]=mapped_column(Numeric(14,2))
    currency: Mapped[str]=mapped_column(String(3),default='INR')
    validity_days: Mapped[int|None]=mapped_column(Integer,nullable=True)
    is_active: Mapped[bool]=mapped_column(Boolean,default=True)

class ClientSubscription(Base):
    __tablename__='client_subscriptions'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    plan_name: Mapped[str]=mapped_column(String(140))
    monthly_fee: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    monthly_credits: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    billing_day: Mapped[int]=mapped_column(Integer,default=1)
    status: Mapped[str]=mapped_column(String(20),default='active',index=True)
    starts_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    next_renewal_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    razorpay_subscription_id: Mapped[str|None]=mapped_column(String(120))
    auto_renew_authorised: Mapped[bool]=mapped_column(Boolean,default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)

class AIUsageRecord(Base):
    __tablename__='ai_usage_records'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    job_id: Mapped[str|None]=mapped_column(ForeignKey('tryon_jobs.id'),unique=True,index=True)
    provider: Mapped[str]=mapped_column(String(60),default='openai')
    project_code: Mapped[str|None]=mapped_column(String(100),index=True)
    model: Mapped[str]=mapped_column(String(100))
    modality: Mapped[str]=mapped_column(String(30),default='image')
    input_units: Mapped[int|None]=mapped_column(Integer)
    output_units: Mapped[int|None]=mapped_column(Integer)
    provider_cost_usd: Mapped[float]=mapped_column(Numeric(14,6),default=0)
    usd_inr_rate: Mapped[float]=mapped_column(Numeric(12,6),default=0)
    provider_cost_inr: Mapped[float]=mapped_column(Numeric(14,4),default=0)
    customer_charge_inr: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    markup_percent: Mapped[float]=mapped_column(Numeric(8,3),default=0)
    pricing_version: Mapped[str]=mapped_column(String(40),default='v1')
    status: Mapped[str]=mapped_column(String(20),default='recorded',index=True)
    latency_ms: Mapped[int|None]=mapped_column(Integer)
    usage_metadata: Mapped[dict|None]=mapped_column(JSON)
    occurred_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)

class AIPricingRule(Base):
    __tablename__='ai_pricing_rules'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    provider: Mapped[str]=mapped_column(String(60),default='openai')
    model: Mapped[str]=mapped_column(String(100))
    modality: Mapped[str]=mapped_column(String(30),default='image')
    input_rate_per_million_usd: Mapped[float]=mapped_column(Numeric(14,6),default=0)
    output_rate_per_million_usd: Mapped[float]=mapped_column(Numeric(14,6),default=0)
    markup_percent: Mapped[float]=mapped_column(Numeric(8,3),default=0)
    usd_inr_rate: Mapped[float]=mapped_column(Numeric(12,6),default=0)
    version: Mapped[str]=mapped_column(String(40),default='v1')
    effective_from: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    is_active: Mapped[bool]=mapped_column(Boolean,default=True)

class ClientCreditPurchase(Base):
    __tablename__='client_credit_purchases'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    package_id: Mapped[str]=mapped_column(ForeignKey('client_credit_packages.id'))
    wallet_id: Mapped[str]=mapped_column(ForeignKey('client_service_wallets.id'))
    gateway_order_id: Mapped[str]=mapped_column(String(120),unique=True,index=True)
    gateway_payment_id: Mapped[str|None]=mapped_column(String(120),unique=True)
    amount: Mapped[float]=mapped_column(Numeric(14,2))
    credits: Mapped[float]=mapped_column(Numeric(14,2))
    status: Mapped[str]=mapped_column(String(30),default='created',index=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class AICreditWallet(Base):
    __tablename__ = "ai_credit_wallets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    input_images_balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_images_balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class AICreditTransaction(Base):
    __tablename__ = "ai_credit_transactions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    wallet_id: Mapped[str] = mapped_column(ForeignKey("ai_credit_wallets.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    balance_after: Mapped[float] = mapped_column(Numeric(14, 2))
    input_images_delta: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_images_delta: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_images_after: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_images_after: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    kind: Mapped[str] = mapped_column(String(30))
    reference: Mapped[str | None] = mapped_column(String(100), index=True)
    description: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TryOnCreditPurchase(Base):
    __tablename__ = "tryon_credit_purchases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    wallet_id: Mapped[str] = mapped_column(ForeignKey("ai_credit_wallets.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    input_images: Mapped[int] = mapped_column(Integer)
    output_images: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2))
    gst_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    gateway_order_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="created", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RetailerAICreditSubscription(Base):
    __tablename__ = "retailer_ai_credit_subscriptions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    razorpay_plan_id: Mapped[str] = mapped_column(String(120))
    razorpay_subscription_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="created", index=True)
    monthly_fee: Mapped[float] = mapped_column(Numeric(14, 2), default=499)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    current_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_charge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
