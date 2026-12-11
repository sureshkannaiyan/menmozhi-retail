import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Text, JSON, Numeric, Integer, UniqueConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class Category(Base):
    __tablename__ = 'categories'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey('categories.id', ondelete='SET NULL'), index=True)
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey('tenants.id', ondelete='SET NULL'), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    listing_type: Mapped[str] = mapped_column(String(20), default='products')
    slug: Mapped[str] = mapped_column(String(140), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        Index("uq_categories_tenant_slug", "tenant_id", "slug", unique=True,
              postgresql_where=text("tenant_id IS NOT NULL"), sqlite_where=text("tenant_id IS NOT NULL")),
        Index("uq_categories_global_slug", "slug", unique=True,
              postgresql_where=text("tenant_id IS NULL"), sqlite_where=text("tenant_id IS NULL")),
    )

class Product(Base):
    __tablename__ = 'products'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    sku: Mapped[str] = mapped_column(String(80), index=True)
    barcode: Mapped[str | None] = mapped_column(String(100), index=True)
    name: Mapped[str] = mapped_column(String(220), index=True)
    retailer_id: Mapped[str | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'), index=True)
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey('tenants.id', ondelete='SET NULL'), index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey('categories.id', ondelete='SET NULL'), index=True)
    brand: Mapped[str | None] = mapped_column(String(120), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    purchase_price: Mapped[float | None] = mapped_column(Numeric(14,2))
    selling_price: Mapped[float] = mapped_column(Numeric(14,2))
    discount_price: Mapped[float | None] = mapped_column(Numeric(14,2))
    currency: Mapped[str] = mapped_column(String(3), default='INR')
    hsn_sac: Mapped[str | None] = mapped_column(String(20))
    tax_rate: Mapped[float] = mapped_column(Numeric(5,2), default=0)
    vto_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    cod_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    low_stock_threshold: Mapped[int] = mapped_column(Integer, default=5)
    status: Mapped[str] = mapped_column(String(30), default='pending_approval', index=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    updated_by: Mapped[str | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (
        Index("uq_products_tenant_sku", "tenant_id", "sku", unique=True,
              postgresql_where=text("tenant_id IS NOT NULL"), sqlite_where=text("tenant_id IS NOT NULL")),
        Index("uq_products_global_sku", "sku", unique=True,
              postgresql_where=text("tenant_id IS NULL"), sqlite_where=text("tenant_id IS NULL")),
        Index("uq_products_tenant_barcode", "tenant_id", "barcode", unique=True,
              postgresql_where=text("tenant_id IS NOT NULL AND barcode IS NOT NULL"),
              sqlite_where=text("tenant_id IS NOT NULL AND barcode IS NOT NULL")),
        Index("uq_products_global_barcode", "barcode", unique=True,
              postgresql_where=text("tenant_id IS NULL AND barcode IS NOT NULL"),
              sqlite_where=text("tenant_id IS NULL AND barcode IS NOT NULL")),
    )

class ProductVariant(Base):
    __tablename__ = 'product_variants'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'), index=True)
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey('tenants.id', ondelete='SET NULL'), index=True)
    sku: Mapped[str] = mapped_column(String(80), index=True)
    barcode: Mapped[str | None] = mapped_column(String(100), index=True)
    name: Mapped[str] = mapped_column(String(160))
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    selling_price: Mapped[float | None] = mapped_column(Numeric(14,2))
    image_url: Mapped[str | None] = mapped_column(String(1000))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        Index("uq_product_variants_tenant_sku", "tenant_id", "sku", unique=True,
              postgresql_where=text("tenant_id IS NOT NULL"), sqlite_where=text("tenant_id IS NOT NULL")),
        Index("uq_product_variants_global_sku", "sku", unique=True,
              postgresql_where=text("tenant_id IS NULL"), sqlite_where=text("tenant_id IS NULL")),
        Index("uq_product_variants_tenant_barcode", "tenant_id", "barcode", unique=True,
              postgresql_where=text("tenant_id IS NOT NULL AND barcode IS NOT NULL"),
              sqlite_where=text("tenant_id IS NOT NULL AND barcode IS NOT NULL")),
        Index("uq_product_variants_global_barcode", "barcode", unique=True,
              postgresql_where=text("tenant_id IS NULL AND barcode IS NOT NULL"),
              sqlite_where=text("tenant_id IS NULL AND barcode IS NOT NULL")),
    )

class ProductImage(Base):
    __tablename__ = 'product_images'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'), index=True)
    image_url: Mapped[str] = mapped_column(String(1000))
    alt_text: Mapped[str | None] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ProductApproval(Base):
    __tablename__ = 'product_approvals'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'), index=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    decision: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Inventory(Base):
    __tablename__ = 'inventory'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey('product_variants.id', ondelete='CASCADE'), index=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey('branches.id', ondelete='CASCADE'), index=True, nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    reserved_quantity: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (UniqueConstraint('product_id','variant_id','branch_id',name='uq_inventory_product_variant_branch'),)

class StockMovement(Base):
    __tablename__ = 'stock_movements'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id'), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey('product_variants.id'))
    branch_id: Mapped[str | None] = mapped_column(ForeignKey('branches.id'), index=True, nullable=True)
    movement_type: Mapped[str] = mapped_column(String(30))
    quantity_delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reference: Mapped[str | None] = mapped_column(String(120))
    reason: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

Index('ix_products_status_created', Product.status, Product.created_at)
