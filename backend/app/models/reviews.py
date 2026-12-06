from datetime import datetime, timezone
import uuid
from sqlalchemy import String, DateTime, Integer, Boolean, ForeignKey, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class ProductReview(Base):
    __tablename__ = 'product_reviews'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    product_id: Mapped[str] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    is_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    verified_purchase: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    moderated_by: Mapped[str | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    moderation_note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now, onupdate=now)
    __table_args__ = (UniqueConstraint('product_id', 'customer_id', name='uq_product_review_customer'), Index('ix_product_reviews_public', 'product_id', 'is_visible', 'is_deleted'))
