from pydantic import BaseModel, Field, ConfigDict
from typing import Any
from decimal import Decimal


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=1, max_length=140)
    parent_id: str | None = None
    description: str | None = None
    sort_order: int = 0
    is_active: bool = True
    listing_type: str = Field(default='products', pattern='^(products|services)

class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    barcode: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=220)
    category_id: str | None = None
    brand: str | None = Field(default=None, max_length=120)
    description: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    purchase_price: Decimal | None = Field(default=None, ge=0)
    selling_price: Decimal = Field(ge=0)
    discount_price: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    hsn_sac: str | None = Field(default=None, max_length=20)
    tax_rate: Decimal = Field(default=0, ge=0, le=100)
    vto_eligible: bool = False
    cod_enabled: bool = True
    low_stock_threshold: int = Field(default=5, ge=0)
    initial_stock: int = Field(default=0, ge=0)
    branch_id: str | None = None


class ProductCreateIn(ProductIn):
    pass


class VariantIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    barcode: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=160)
    attributes: dict[str, Any] = Field(default_factory=dict)
    selling_price: Decimal | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=1000)


class ImageIn(BaseModel):
    image_url: str = Field(min_length=1, max_length=1000)
    alt_text: str | None = Field(default=None, max_length=255)
    sort_order: int = 0
    is_primary: bool = False


class StockAdjustmentIn(BaseModel):
    product_id: str
    variant_id: str | None = None
    branch_id: str | None = None
    quantity_delta: int
    movement_type: str = Field(
        default="adjustment",
        pattern="^(opening|purchase|sale|adjustment|return|damage|transfer_in|transfer_out)$",
    )
    reference: str | None = None
    reason: str | None = None


class ApprovalIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str | None = None
    initial_stock: int | None = Field(default=None, ge=0)
    branch_id: str | None = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    sku: str
    name: str
    status: str
    selling_price: Decimal
    currency: str
    is_published: bool
)


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    barcode: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=220)
    category_id: str | None = None
    brand: str | None = Field(default=None, max_length=120)
    description: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    purchase_price: Decimal | None = Field(default=None, ge=0)
    selling_price: Decimal = Field(ge=0)
    discount_price: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    hsn_sac: str | None = Field(default=None, max_length=20)
    tax_rate: Decimal = Field(default=0, ge=0, le=100)
    vto_eligible: bool = True
    cod_enabled: bool = True
    low_stock_threshold: int = Field(default=5, ge=0)
    initial_stock: int = Field(default=0, ge=0)
    branch_id: str | None = None


class ProductCreateIn(ProductIn):
    pass


class VariantIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    barcode: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=160)
    attributes: dict[str, Any] = Field(default_factory=dict)
    selling_price: Decimal | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=1000)


class ImageIn(BaseModel):
    image_url: str = Field(min_length=1, max_length=1000)
    alt_text: str | None = Field(default=None, max_length=255)
    sort_order: int = 0
    is_primary: bool = False


class StockAdjustmentIn(BaseModel):
    product_id: str
    variant_id: str | None = None
    branch_id: str | None = None
    quantity_delta: int
    movement_type: str = Field(
        default="adjustment",
        pattern="^(opening|purchase|sale|adjustment|return|damage|transfer_in|transfer_out)$",
    )
    reference: str | None = None
    reason: str | None = None


class ApprovalIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str | None = None
    initial_stock: int | None = Field(default=None, ge=0)
    branch_id: str | None = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    sku: str
    name: str
    status: str
    selling_price: Decimal
    currency: str
    is_published: bool
