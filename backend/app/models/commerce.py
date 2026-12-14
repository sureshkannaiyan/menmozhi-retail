from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Integer, Boolean, ForeignKey, Numeric, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class CustomerAddress(Base):
    __tablename__='customer_addresses'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str]=mapped_column(ForeignKey('users.id',ondelete='CASCADE'),index=True)
    label: Mapped[str]=mapped_column(String(40),default='Home')
    recipient_name: Mapped[str]=mapped_column(String(160))
    phone: Mapped[str]=mapped_column(String(30))
    line1: Mapped[str]=mapped_column(String(255)); line2: Mapped[str|None]=mapped_column(String(255))
    city: Mapped[str]=mapped_column(String(100)); state: Mapped[str]=mapped_column(String(100))
    pincode: Mapped[str]=mapped_column(String(12)); country: Mapped[str]=mapped_column(String(80),default='India')
    is_default: Mapped[bool]=mapped_column(Boolean,default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)

class ShoppingCartItem(Base):
    __tablename__='shopping_cart_items'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str]=mapped_column(ForeignKey('users.id',ondelete='CASCADE'),index=True)
    tenant_id: Mapped[str | None]=mapped_column(ForeignKey('tenants.id',ondelete='SET NULL'),index=True)
    product_id: Mapped[str]=mapped_column(ForeignKey('products.id',ondelete='CASCADE'),index=True)
    variant_id: Mapped[str|None]=mapped_column(ForeignKey('product_variants.id',ondelete='SET NULL'))
    quantity: Mapped[int]=mapped_column(Integer,default=1)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
    __table_args__=(UniqueConstraint('user_id','product_id','variant_id',name='uq_cart_user_product_variant'),)

class WishlistItem(Base):
    __tablename__='wishlist_items'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str]=mapped_column(ForeignKey('users.id',ondelete='CASCADE'),index=True)
    tenant_id: Mapped[str | None]=mapped_column(ForeignKey('tenants.id',ondelete='SET NULL'),index=True)
    product_id: Mapped[str]=mapped_column(ForeignKey('products.id',ondelete='CASCADE'),index=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    __table_args__=(UniqueConstraint('user_id','product_id',name='uq_wishlist_user_product'),)

class RetailOrder(Base):
    __tablename__='retail_orders'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_number: Mapped[str]=mapped_column(String(40),unique=True,index=True)
    user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    guest_name: Mapped[str|None]=mapped_column(String(160),nullable=True)
    guest_email: Mapped[str|None]=mapped_column(String(254),nullable=True,index=True)
    guest_phone: Mapped[str|None]=mapped_column(String(30),nullable=True)
    guest_access_token_hash: Mapped[str|None]=mapped_column(String(64),nullable=True,index=True)
    guest_access_expires_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    retailer_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),index=True)
    tenant_id: Mapped[str|None]=mapped_column(ForeignKey('tenants.id',ondelete='SET NULL'),index=True)
    branch_id: Mapped[str|None]=mapped_column(ForeignKey('branches.id'))
    status: Mapped[str]=mapped_column(String(30),default='pending_payment',index=True)
    payment_status: Mapped[str]=mapped_column(String(30),default='pending',index=True)
    payment_method: Mapped[str]=mapped_column(String(30))
    address_snapshot: Mapped[dict]=mapped_column(JSON)
    subtotal: Mapped[float]=mapped_column(Numeric(14,2)); discount: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    tax_amount: Mapped[float]=mapped_column(Numeric(14,2)); shipping_amount: Mapped[float]=mapped_column(Numeric(14,2),default=0)
    total: Mapped[float]=mapped_column(Numeric(14,2)); currency: Mapped[str]=mapped_column(String(3),default='INR')
    idempotency_key: Mapped[str]=mapped_column(String(100),unique=True)
    notes: Mapped[str|None]=mapped_column(Text)
    buyer_gst_requested: Mapped[bool]=mapped_column(Boolean,default=False)
    buyer_gstin: Mapped[str|None]=mapped_column(String(15),nullable=True)
    buyer_gst_name: Mapped[str|None]=mapped_column(String(160),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)

class RetailOrderItem(Base):
    __tablename__='retail_order_items'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_id: Mapped[str]=mapped_column(ForeignKey('retail_orders.id',ondelete='CASCADE'),index=True)
    product_id: Mapped[str]=mapped_column(ForeignKey('products.id'))
    variant_id: Mapped[str|None]=mapped_column(ForeignKey('product_variants.id'))
    sku: Mapped[str]=mapped_column(String(80)); product_name: Mapped[str]=mapped_column(String(220))
    quantity: Mapped[int]=mapped_column(Integer); unit_price: Mapped[float]=mapped_column(Numeric(14,2))
    tax_rate: Mapped[float]=mapped_column(Numeric(5,2)); tax_amount: Mapped[float]=mapped_column(Numeric(14,2))
    line_total: Mapped[float]=mapped_column(Numeric(14,2))

class OrderInventoryReservation(Base):
    __tablename__='order_inventory_reservations'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_id: Mapped[str]=mapped_column(ForeignKey('retail_orders.id',ondelete='CASCADE'),index=True)
    inventory_id: Mapped[str]=mapped_column(ForeignKey('inventory.id'),index=True)
    quantity: Mapped[int]=mapped_column(Integer)
    status: Mapped[str]=mapped_column(String(20),default='reserved')
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)

class RetailPayment(Base):
    __tablename__='retail_payments'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_id: Mapped[str]=mapped_column(ForeignKey('retail_orders.id'),index=True)
    gateway: Mapped[str]=mapped_column(String(30)); gateway_order_id: Mapped[str|None]=mapped_column(String(120),index=True)
    gateway_payment_id: Mapped[str|None]=mapped_column(String(120),unique=True)
    amount: Mapped[float]=mapped_column(Numeric(14,2)); currency: Mapped[str]=mapped_column(String(3))
    status: Mapped[str]=mapped_column(String(30),default='created')
    raw_payload: Mapped[dict|None]=mapped_column(JSON)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)

class RetailRefund(Base):
    __tablename__='retail_refunds'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    payment_id: Mapped[str]=mapped_column(ForeignKey('retail_payments.id'),index=True)
    gateway_refund_id: Mapped[str|None]=mapped_column(String(120),unique=True)
    amount: Mapped[float]=mapped_column(Numeric(14,2)); status: Mapped[str]=mapped_column(String(30),default='requested',index=True)
    reason: Mapped[str]=mapped_column(Text)
    refund_method: Mapped[str]=mapped_column(String(20),default='gateway')
    reference: Mapped[str|None]=mapped_column(String(120),nullable=True)
    actor_user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    processed_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)

class RetailInvoice(Base):
    __tablename__='retail_invoices'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_id: Mapped[str]=mapped_column(ForeignKey('retail_orders.id'),unique=True,index=True)
    invoice_number: Mapped[str]=mapped_column(String(50),unique=True,index=True)
    file_path: Mapped[str]=mapped_column(Text)
    supplier_snapshot: Mapped[dict]=mapped_column(JSON)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class CommerceActivityEvent(Base):
    __tablename__='commerce_activity_events'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    tenant_id: Mapped[str|None]=mapped_column(ForeignKey('tenants.id',ondelete='SET NULL'),index=True)
    event_type: Mapped[str]=mapped_column(String(40),index=True)
    product_id: Mapped[str|None]=mapped_column(ForeignKey('products.id',ondelete='SET NULL'),nullable=True,index=True)
    variant_id: Mapped[str|None]=mapped_column(ForeignKey('product_variants.id',ondelete='SET NULL'),nullable=True)
    product_name: Mapped[str]=mapped_column(String(220))
    sku: Mapped[str|None]=mapped_column(String(80))
    variant_name: Mapped[str|None]=mapped_column(String(160))
    quantity: Mapped[int]=mapped_column(Integer,default=1)
    unit_price: Mapped[float|None]=mapped_column(Numeric(14,2),nullable=True)
    currency: Mapped[str]=mapped_column(String(3),default='INR')
    extra_data: Mapped[dict|None]=mapped_column(JSON,nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)


class RetailOrderStatusEvent(Base):
    __tablename__='retail_order_status_events'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    order_id: Mapped[str]=mapped_column(ForeignKey('retail_orders.id',ondelete='CASCADE'),index=True)
    actor_user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    previous_status: Mapped[str|None]=mapped_column(String(30),nullable=True)
    new_status: Mapped[str]=mapped_column(String(30),index=True)
    note: Mapped[str]=mapped_column(Text,default='')
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)


class CustomerIssue(Base):
    __tablename__='customer_issues'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    issue_number: Mapped[str]=mapped_column(String(40),unique=True,index=True)
    user_id: Mapped[str]=mapped_column(ForeignKey('users.id',ondelete='CASCADE'),index=True)
    order_id: Mapped[str|None]=mapped_column(ForeignKey('retail_orders.id',ondelete='SET NULL'),nullable=True,index=True)
    assigned_to_user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    subject: Mapped[str]=mapped_column(String(180))
    category: Mapped[str]=mapped_column(String(40),default='general',index=True)
    description: Mapped[str]=mapped_column(Text)
    status: Mapped[str]=mapped_column(String(30),default='open',index=True)
    priority: Mapped[str]=mapped_column(String(20),default='normal',index=True)
    resolution_note: Mapped[str|None]=mapped_column(Text,nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
    resolved_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class CustomerIssueMessage(Base):
    __tablename__='customer_issue_messages'
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    issue_id: Mapped[str]=mapped_column(ForeignKey('customer_issues.id',ondelete='CASCADE'),index=True)
    sender_user_id: Mapped[str|None]=mapped_column(ForeignKey('users.id',ondelete='SET NULL'),nullable=True,index=True)
    message: Mapped[str]=mapped_column(Text)
    is_internal: Mapped[bool]=mapped_column(Boolean,default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,index=True)
