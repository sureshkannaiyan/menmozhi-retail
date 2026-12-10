from datetime import datetime, timezone, date
from sqlalchemy import String, DateTime, Date, Integer, Boolean, ForeignKey, Numeric, Text, UniqueConstraint, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base
import uuid
def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class ClientServiceWallet(Base):
    __tablename__="client_service_wallets"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    currency: Mapped[str]=mapped_column(String(3),default="INR")
    balance: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    monthly_allocation: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    spending_limit: Mapped[float|None]=mapped_column(Numeric(14,2),nullable=True)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)

class ClientCreditTransaction(Base):
    __tablename__="client_credit_transactions"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    wallet_id: Mapped[str]=mapped_column(ForeignKey("client_service_wallets.id"),index=True)
    amount: Mapped[float]=mapped_column(Numeric(14,2))
    balance_after: Mapped[float]=mapped_column(Numeric(14,2))
    kind: Mapped[str]=mapped_column(String(30))
    reference: Mapped[str|None]=mapped_column(String(100),index=True)
    description: Mapped[str]=mapped_column(Text,default="")
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)

class TryOnQuotaSetting(Base):
    __tablename__="tryon_quota_settings"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    owner_user_id: Mapped[str|None]=mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=True)
    daily_limit: Mapped[int]=mapped_column(Integer,default=9)
    client_ceiling: Mapped[int]=mapped_column(Integer,default=9)
    service_charge: Mapped[float]=mapped_column(Numeric(12,2),default=0)
    enabled: Mapped[bool]=mapped_column(Boolean,default=True)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)

class TryOnJob(Base):
    __tablename__="tryon_jobs"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    shopper_id: Mapped[str]=mapped_column(ForeignKey("users.id"),index=True)
    product_id: Mapped[str|None]=mapped_column(ForeignKey("products.id"),index=True,nullable=True)
    status: Mapped[str]=mapped_column(String(20),default="queued",index=True)
    idempotency_key: Mapped[str]=mapped_column(String(100),unique=True)
    customer_image_path: Mapped[str]=mapped_column(Text)
    customer_images: Mapped[dict|None]=mapped_column(JSON,nullable=True)
    garment_image_path: Mapped[str|None]=mapped_column(Text,nullable=True)
    selected_views: Mapped[list|None]=mapped_column(JSON,nullable=True)
    photo_storage_consent: Mapped[bool]=mapped_column(Boolean, default=False, nullable=False)
    result_image_path: Mapped[str|None]=mapped_column(Text)
    result_images: Mapped[dict|None]=mapped_column(JSON,nullable=True)
    error_message: Mapped[str|None]=mapped_column(Text)
    charge_amount: Mapped[float]=mapped_column(Numeric(12,2),default=0)
    credit_units: Mapped[int]=mapped_column(Integer,default=0)
    legacy_credit_units: Mapped[int]=mapped_column(Integer,default=0)
    purchased_input_units: Mapped[int]=mapped_column(Integer,default=0)
    purchased_output_units: Mapped[int]=mapped_column(Integer,default=0)
    input_image_count: Mapped[int]=mapped_column(Integer,default=1)
    output_image_count: Mapped[int]=mapped_column(Integer,default=1)
    quota_date: Mapped[date]=mapped_column(Date,index=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    started_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    completed_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    provider_usage: Mapped[dict|None]=mapped_column(JSON,nullable=True)

class TryOnDailyUsage(Base):
    __tablename__="tryon_daily_usage"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    shopper_id: Mapped[str]=mapped_column(ForeignKey("users.id"),index=True)
    usage_date: Mapped[date]=mapped_column(Date,index=True)
    successful_count: Mapped[int]=mapped_column(Integer,default=0)
    __table_args__=(UniqueConstraint("shopper_id","usage_date",name="uq_tryon_shopper_day"),)
