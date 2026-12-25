import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ProductStatus = Literal["draft", "published"]


def slugify(value: str, fallback: str = "product") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return s or fallback


def squash_spaces(value):
    return " ".join(value.split()) if isinstance(value, str) else value


class Variant(BaseModel):
    name: str = Field(default="", max_length=120)
    price: int = Field(default=0, ge=0)
    stock: int = Field(default=0, ge=0)
    img: str = ""


class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    bn: str = Field(default="", max_length=200)
    brand: str = Field(default="", max_length=120)
    category: str = Field(default="", max_length=80)
    description: str = ""
    price: int = Field(ge=1, le=100_000_000)
    compare_price: int = Field(default=0, ge=0, le=100_000_000)
    stock: int = Field(default=0, ge=0, le=10_000_000)
    status: ProductStatus = "draft"
    emoji: str = Field(default="🛍️", max_length=16)
    bg: str = Field(default="#f0edff", max_length=16)
    img: str = ""
    photos: list[str] = Field(default_factory=list)
    variants: list[Variant] = Field(default_factory=list)
    slug: str = Field(default="", max_length=200)
    seo_title: str = Field(default="", max_length=200)
    seo_desc: str = Field(default="", max_length=400)
    featured: bool = False

    @field_validator(
        "name", "bn", "brand", "category", "description", "seo_title", "seo_desc", "slug",
        mode="before",
    )
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("category", mode="before")
    @classmethod
    def _tidy_category(cls, v):
        return squash_spaces(v)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v:
            raise ValueError("Product name is required")
        return v

    @model_validator(mode="after")
    def _rules(self):
        if self.compare_price and self.compare_price <= self.price:
            self.compare_price = 0
        if not self.slug:
            self.slug = slugify(self.name)
        return self


class ProductCreate(ProductBase):
    pass


class ProductUpdate(ProductBase):
    stock: int | None = Field(default=None, ge=0, le=10_000_000)


class ProductOut(ProductBase):
    id: int
    merchant_id: int
    low_stock_at: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProductRow(ProductOut):
    held: int = 0
    available: int = 0


class ProductCounts(BaseModel):
    all: int = 0
    shown: int = 0
    hidden: int = 0
    low: int = 0
    out: int = 0


class ProductList(BaseModel):
    items: list[ProductRow]
    total: int
    page: int
    per: int
    pages: int
    counts: ProductCounts
    categories: list[str]
    brands: list[str] = Field(default_factory=list)


class StatusUpdate(BaseModel):
    status: ProductStatus


class BulkAction(BaseModel):
    action: Literal["publish", "draft", "delete"]
    ids: list[int] = Field(min_length=1, max_length=1000)


class BulkResult(BaseModel):
    affected: int


class UploadResult(BaseModel):
    url: str
    bytes: int


# ===== Categories =====


class CategoryPatch(BaseModel):
    """Only the fields that are sent get changed."""

    name: str = Field(default="", min_length=1, max_length=80)
    bn: str = Field(default="", max_length=80)
    img: str = Field(default="", max_length=2000)
    visible: bool = True

    @field_validator("name", "bn", mode="before")
    @classmethod
    def _tidy(cls, v):
        return squash_spaces(v)

    @field_validator("name")
    @classmethod
    def _not_reserved(cls, v: str) -> str:
        if v.lower() == "all":  # "All" means "no filter" in the product and stock lists
            raise ValueError("“All” can’t be used as a category name")
        return v


class CategoryCreate(CategoryPatch):
    name: str = Field(min_length=1, max_length=80)


class CategoryOut(BaseModel):
    id: int
    name: str
    bn: str
    slug: str
    img: str
    position: int
    visible: bool
    products: int = 0

    model_config = ConfigDict(from_attributes=True)


class CategoryList(BaseModel):
    items: list[CategoryOut]
    total: int
    uncategorized: int


class CategoryOrder(BaseModel):
    ids: list[int] = Field(max_length=2000)


# ===== Orders =====

OrderStatus = Literal["pending", "confirmed", "shipped", "delivered", "cancelled", "returned"]


class OrderItemOut(BaseModel):
    id: int
    product_id: int | None
    name: str
    variant: str
    image: str
    price: int
    qty: int
    deducted_qty: int = 0

    model_config = ConfigDict(from_attributes=True)


class OrderEvent(BaseModel):
    label: str
    at: datetime


class OrderOut(BaseModel):
    id: int
    merchant_id: int
    order_no: str
    customer_name: str
    customer_phone: str
    customer_address: str
    city: str
    note: str
    status: OrderStatus
    payment_method: str
    subtotal: int
    delivery_fee: int
    discount: int
    total: int
    paid_amount: int = 0
    merchant_note: str = ""
    events: list[OrderEvent] = Field(default_factory=list)
    items: list[OrderItemOut]
    restockable: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrderCounts(BaseModel):
    all: int = 0
    pending: int = 0
    confirmed: int = 0
    shipped: int = 0
    delivered: int = 0
    cancelled: int = 0
    returned: int = 0


class OrderSummary(BaseModel):
    needs_action: int = 0
    to_ship: int = 0
    in_courier: int = 0
    delivered: int = 0
    revenue: int = 0
    cancelled_returned: int = 0


class OrderTodo(BaseModel):
    call: int = 0
    pack: int = 0
    courier: int = 0
    money: int = 0
    putback: int = 0
    money_due: int = 0
    courier_due: int = 0


class OrderList(BaseModel):
    items: list[OrderOut]
    total: int
    page: int
    per: int
    pages: int
    counts: OrderCounts
    summary: OrderSummary
    todo: OrderTodo


class OrderStatusUpdate(BaseModel):
    status: OrderStatus
    force: bool = False


class OrderPaidIn(BaseModel):
    paid_amount: int = Field(ge=0, le=100_000_000)


class OrderPaymentIn(BaseModel):
    amount: int = Field(ge=1, le=100_000_000)
    note: str = Field(default="", max_length=200)

    @field_validator("note", mode="before")
    @classmethod
    def _strip_note(cls, v):
        return v.strip() if isinstance(v, str) else v


class OrderDeliveryIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    customer_phone: str = Field(min_length=3, max_length=20)
    customer_address: str = Field(default="", max_length=1000)
    city: str = Field(default="", max_length=60)
    delivery_fee: int = Field(default=0, ge=0, le=100_000)

    @field_validator("customer_name", "customer_phone", "customer_address", "city", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("customer_name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("Recipient name is required")
        return v


class OrderNoteIn(BaseModel):
    merchant_note: str = Field(default="", max_length=1000)


class OrderItemUpdateIn(BaseModel):
    price: int = Field(ge=1, le=100_000_000)
    qty: int = Field(ge=1, le=10_000)


class OrderItemAddIn(BaseModel):
    product_id: int
    qty: int = Field(default=1, ge=1, le=10_000)


# ===== Stock =====


class StockCounts(BaseModel):
    all: int = 0
    in_stock: int = 0
    low: int = 0
    out: int = 0


StockReason = Literal[
    "opening", "restock", "sale", "order_undo", "return", "sold_elsewhere", "damaged", "correction"
]
StockAdjustReason = Literal["restock", "sold_elsewhere", "damaged", "return", "correction"]


class StockItemOut(ProductOut):
    held: int = 0
    available: int = 0
    sold_30d: int = 0


class ProductPieces(BaseModel):
    waiting: int = 0
    pack: int = 0
    courier: int = 0
    delivered: int = 0
    came_back: int = 0


class ProductDay(BaseModel):
    date: str
    qty: int = 0


class ProductOrderRow(BaseModel):
    id: int
    order_no: str
    customer_name: str
    status: str
    created_at: datetime
    qty: int = 0
    amount: int = 0


class ProductOverview(BaseModel):
    product: StockItemOut
    pieces: ProductPieces
    earned: int = 0
    days: list[ProductDay] = Field(default_factory=list)
    orders: list[ProductOrderRow] = Field(default_factory=list)
    orders_total: int = 0


class StockSummary(BaseModel):
    products: int = 0
    units: int = 0
    held: int = 0
    low: int = 0
    out: int = 0
    value: int = 0


class StockList(BaseModel):
    items: list[StockItemOut]
    total: int
    page: int
    per: int
    pages: int
    counts: StockCounts
    summary: StockSummary
    categories: list[str]


class StockUpdateIn(BaseModel):
    stock: int = Field(ge=0, le=10_000_000)
    note: str = Field(default="", max_length=240)

    @field_validator("note", mode="before")
    @classmethod
    def _strip_note(cls, v):
        return v.strip() if isinstance(v, str) else v


class StockAdjustIn(BaseModel):
    mode: Literal["add", "remove", "set"]
    qty: int = Field(ge=0, le=10_000_000)
    reason: StockAdjustReason
    note: str = Field(default="", max_length=240)

    @field_validator("note", mode="before")
    @classmethod
    def _strip_note(cls, v):
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def _qty_for_mode(self):
        if self.mode in ("add", "remove") and self.qty < 1:
            raise ValueError("Quantity must be at least 1")
        return self


class StockSettingsIn(BaseModel):
    low_stock_at: int = Field(ge=0, le=100_000)


class StockMovementOut(BaseModel):
    id: int
    product_id: int | None
    product_name: str
    delta: int
    stock_before: int
    stock_after: int
    reason: str
    note: str
    order_id: int | None
    order_no: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StockUpdateOut(BaseModel):
    product: StockItemOut
    movement: StockMovementOut | None = None


class StockMovementList(BaseModel):
    items: list[StockMovementOut]
    total: int
    page: int
    per: int
    pages: int
