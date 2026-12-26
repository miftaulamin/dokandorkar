import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .districts import DISTRICTS, lanes_for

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
    customer_email: str = ""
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


# ===== Shop settings =====

BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
PHONE_RE = re.compile(r"^01[3-9][0-9]{8}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


def normalize_phone(value):
    """Bangla digits to 0-9, drop spaces/dashes/dots/brackets, +880/00880/880 -> 0."""
    if not isinstance(value, str):
        return value
    s = value.translate(BANGLA_DIGITS)
    s = re.sub(r"[\s\-.()]", "", s)
    if s.startswith("+880"):
        s = "0" + s[4:]
    elif s.startswith("00880"):
        s = "0" + s[5:]
    elif s.startswith("880"):
        s = "0" + s[3:]
    if s and not PHONE_RE.fullmatch(s):
        raise ValueError("Write an 11-digit number, like 01712345678")
    return s


class ShopUpdate(BaseModel):
    name: str = Field(max_length=120)
    tagline: str = Field(default="", max_length=160)
    logo: str = Field(default="", max_length=500)
    phone: str = Field(default="", max_length=20)
    whatsapp: str = Field(default="", max_length=20)
    email: str = Field(default="", max_length=200)
    address: str = Field(default="", max_length=500)
    hours: str = Field(default="", max_length=160)
    icon: str = Field(default="", max_length=500)
    business_type: str = Field(default="", max_length=40)
    language: Literal["bn", "en"] = "bn"
    show_sold: bool = False
    ask_email: bool = False
    promo_box: bool = True
    policy_tick: bool = False

    @field_validator("name", "tagline", "hours", "business_type", mode="before")
    @classmethod
    def _squash(cls, v):
        return squash_spaces(v)

    @field_validator("logo", "icon", "email", "address", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("phone", "whatsapp", mode="before")
    @classmethod
    def _phone(cls, v):
        return normalize_phone(v)

    @field_validator("name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("Write your shop name")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        if v and not EMAIL_RE.fullmatch(v):
            raise ValueError("Write an email address like name@example.com")
        return v

    @field_validator("logo", "icon")
    @classmethod
    def _logo(cls, v: str) -> str:
        if v and not (v.startswith("/uploads/") or v.startswith("https://")):
            raise ValueError("Upload a picture, or use a link that starts with https://")
        return v


class ShopOut(BaseModel):
    name: str
    tagline: str
    logo: str
    phone: str
    whatsapp: str
    email: str
    address: str
    hours: str
    icon: str
    business_type: str
    language: str
    show_sold: bool
    ask_email: bool
    promo_box: bool
    policy_tick: bool
    slug: str

    model_config = ConfigDict(from_attributes=True)


# ===== Delivery charges =====

DeliveryMode = Literal["custom", "steadfast"]
ParcelWeight = Literal[500, 1000, 2000, 3000, 5000]


class SpecialFee(BaseModel):
    district: str = Field(max_length=80)
    fee: int = Field(ge=0, le=10_000)

    @field_validator("district", mode="before")
    @classmethod
    def _trim_district(cls, v):
        return v.strip() if isinstance(v, str) else v


class DeliveryUpdate(BaseModel):
    mode: DeliveryMode = "custom"
    from_district: str = Field(default="", max_length=80)
    weight_g: ParcelWeight = 500
    same_fee: int = Field(default=60, ge=0, le=10_000)
    other_fee: int = Field(default=120, ge=0, le=10_000)
    special: list[SpecialFee] = Field(default_factory=list, max_length=64)
    fixes: dict[str, int] = Field(default_factory=dict)
    free_over: int = Field(default=0, ge=0, le=1_000_000)
    same_days: str = Field(default="", max_length=40)
    other_days: str = Field(default="", max_length=40)

    @field_validator("from_district", "same_days", "other_days", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("fixes")
    @classmethod
    def _fixes_range(cls, v: dict[str, int]) -> dict[str, int]:
        for fee in v.values():
            if not 0 <= fee <= 10_000:
                raise ValueError("Fees must be between 0 and 10000")
        return v

    @model_validator(mode="after")
    def _rules(self):
        if self.from_district and self.from_district not in DISTRICTS:
            raise ValueError("Choose a district from the list")
        seen: set[str] = set()
        for item in self.special:
            if item.district not in DISTRICTS:
                raise ValueError("Choose a district from the list")
            if item.district in seen:
                raise ValueError("Each district can have only one special price")
            if item.district == self.from_district:
                raise ValueError("Your own district already has a price")
            seen.add(item.district)
        allowed = set(lanes_for(self.from_district))
        self.fixes = {lane: fee for lane, fee in self.fixes.items() if lane in allowed}
        return self


class DeliveryOut(BaseModel):
    mode: str
    from_district: str
    weight_g: int
    same_fee: int
    other_fee: int
    special: list[SpecialFee]
    fixes: dict[str, int]
    free_over: int
    same_days: str
    other_days: str
    districts: list[str]


class SteadfastRateOut(BaseModel):
    lane: str
    charge: int
    districts: list[str]


class SteadfastOut(BaseModel):
    from_district: str
    weight_g: int
    fetched_at: datetime
    stale: bool
    rates: list[SteadfastRateOut]


class QuoteOut(BaseModel):
    fee: int
    normal_fee: int
    free: bool
    days: str
    mode: str
    courier_cost: int | None


# ===== Homepage banners =====

BANNER_IMG_MAX = 500
BANNER_LINK_MAX = 500
BANNER_ALT_MAX = 160
BANNER_SIZE_MAX = 20000
BANNER_MAIN_MAX = 6


def banner_img_ok(value: str) -> bool:
    return value.startswith("/uploads/") or value.startswith("https://")


def banner_link_ok(value: str) -> bool:
    if value == "":
        return True
    if len(value) > BANNER_LINK_MAX:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in value):
        return False
    if value.startswith("https://"):
        return len(value) > len("https://")
    return value.startswith("/") and not value.startswith("//") and "\\" not in value


def _banner_size(value) -> int:
    if isinstance(value, bool):
        return 0
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if n < 0:
        return 0
    if n > BANNER_SIZE_MAX:
        return BANNER_SIZE_MAX
    return n


def clean_banner(raw):
    """One stored banner, or None when its picture is missing or unsafe."""
    if not isinstance(raw, dict):
        return None
    img = raw.get("img")
    img = img.strip() if isinstance(img, str) else ""
    if not img or len(img) > BANNER_IMG_MAX or not banner_img_ok(img):
        return None
    link = raw.get("link")
    link = link.strip() if isinstance(link, str) else ""
    if not banner_link_ok(link):
        link = ""
    alt = raw.get("alt")
    alt = alt.strip() if isinstance(alt, str) else ""
    return {
        "img": img,
        "link": link,
        "alt": alt[:BANNER_ALT_MAX],
        "w": _banner_size(raw.get("w")),
        "h": _banner_size(raw.get("h")),
    }


def clean_banners(raw) -> dict:
    """Always returns {"main": [...], "side": {...} or None}, even for old/broken data."""
    source = raw if isinstance(raw, dict) else {}
    main = []
    raw_main = source.get("main")
    if isinstance(raw_main, list):
        for item in raw_main:
            banner = clean_banner(item)
            if banner is not None:
                main.append(banner)
            if len(main) >= BANNER_MAIN_MAX:
                break
    side = clean_banner(source.get("side"))
    return {"main": main, "side": side}


class BannerIn(BaseModel):
    img: str = Field(max_length=BANNER_IMG_MAX)
    link: str = Field(default="", max_length=BANNER_LINK_MAX)
    alt: str = Field(default="", max_length=BANNER_ALT_MAX)
    w: int = Field(default=0, ge=0, le=BANNER_SIZE_MAX)
    h: int = Field(default=0, ge=0, le=BANNER_SIZE_MAX)

    @field_validator("img", "link", "alt", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("w", "h", mode="before")
    @classmethod
    def _size_int(cls, v):
        if isinstance(v, bool):
            raise ValueError("Use a whole number")
        return v

    @field_validator("img")
    @classmethod
    def _img(cls, v: str) -> str:
        if not v:
            raise ValueError("Choose a banner picture")
        if not banner_img_ok(v):
            raise ValueError("Upload a picture, or use a link that starts with https://")
        return v

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        if not banner_link_ok(v):
            raise ValueError("Use a shop page that starts with /, or a link that starts with https://")
        return v


class BannersIn(BaseModel):
    main: list[BannerIn] = Field(default_factory=list, max_length=BANNER_MAIN_MAX)
    side: BannerIn | None = None


class BannerOut(BaseModel):
    img: str
    link: str = ""
    alt: str = ""
    w: int = 0
    h: int = 0


class BannersOut(BaseModel):
    main: list[BannerOut] = Field(default_factory=list)
    side: BannerOut | None = None


# ===== Storefront =====


class StoreCategoryOut(BaseModel):
    name: str
    bn: str = ""
    slug: str
    img: str = ""
    count: int = 0


class StoreDeliveryOut(BaseModel):
    free_over: int = 0
    from_district: str = ""
    same_days: str = ""
    other_days: str = ""


class StoreShopOut(BaseModel):
    slug: str
    name: str
    tagline: str = ""
    logo: str = ""
    icon: str = ""
    phone: str = ""
    whatsapp: str = ""
    email: str = ""
    address: str = ""
    hours: str = ""
    language: str = "bn"
    ask_email: bool = False
    banners: BannersOut = Field(default_factory=BannersOut)
    categories: list[StoreCategoryOut] = Field(default_factory=list)
    delivery: StoreDeliveryOut
    districts: list[str] = Field(default_factory=list)
    district_fees: dict[str, int] = Field(default_factory=dict)


class StoreProductOut(BaseModel):
    id: int
    slug: str
    name: str
    bn: str = ""
    brand: str = ""
    category: str = ""
    category_slug: str = ""
    price: int
    compare_price: int = 0
    img: str = ""
    featured: bool = False
    bestseller: bool = False
    has_options: bool = False
    max_qty: int = 0
    sold: int | None = None


class StoreOptionOut(BaseModel):
    name: str
    price: int
    img: str = ""


class StoreProductDetailOut(StoreProductOut):
    description: str = ""
    photos: list[str] = Field(default_factory=list)
    options: list[StoreOptionOut] = Field(default_factory=list)
    seo_title: str = ""
    seo_desc: str = ""


class StoreProductList(BaseModel):
    items: list[StoreProductOut]


class StoreQuoteOut(BaseModel):
    fee: int
    normal_fee: int
    free: bool
    days: str


class StoreOrderItemIn(BaseModel):
    product_id: int = Field(ge=1)
    option: str = Field(default="", max_length=120)
    qty: int = Field(ge=1, le=20)

    @field_validator("option", mode="before")
    @classmethod
    def _trim_option(cls, v):
        return v.strip() if isinstance(v, str) else v


class StoreOrderIn(BaseModel):
    request_key: str
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=1, max_length=20)
    email: str = Field(default="", max_length=200)
    district: str = Field(min_length=1, max_length=80)
    address: str = Field(min_length=5, max_length=500)
    note: str = Field(default="", max_length=300)
    items: list[StoreOrderItemIn] = Field(min_length=1, max_length=30)
    expected_total: int = Field(ge=0)

    @field_validator("request_key", mode="before")
    @classmethod
    def _request_key(cls, v):
        if not isinstance(v, str):
            raise ValueError("request_key must be a UUID")
        try:
            return str(uuid.UUID(v.strip()))
        except (ValueError, AttributeError):
            raise ValueError("request_key must be a UUID")

    @field_validator("name", "email", "district", "address", "note", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        if not isinstance(v, str):
            return v
        v = normalize_phone(v)
        if not v:
            raise ValueError("Phone number is required")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        if v and not EMAIL_RE.fullmatch(v):
            raise ValueError("Write an email address like name@example.com")
        return v

    @field_validator("district")
    @classmethod
    def _district(cls, v: str) -> str:
        if v not in DISTRICTS:
            raise ValueError("Choose a district from the list")
        return v


class StoreOrderItemOut(BaseModel):
    name: str
    option: str = ""
    image: str = ""
    price: int
    qty: int


class StoreOrderOut(BaseModel):
    order_no: str
    name: str
    phone: str
    district: str
    address: str
    subtotal: int
    delivery_fee: int
    total: int
    days: str = ""
    items: list[StoreOrderItemOut] = Field(default_factory=list)


# ===== Accounts =====


def canonical_login(value) -> str:
    """One login field: an email (stored lowercase) or a Bangladeshi mobile (01XXXXXXXXX)."""
    if not isinstance(value, str):
        raise ValueError("Write a mobile number or email")
    raw = value.strip()
    if not raw:
        raise ValueError("Write a mobile number or email")
    if "@" in raw:
        email = raw.lower()
        if len(email) > 200 or not EMAIL_RE.fullmatch(email):
            raise ValueError("Write a mobile number or email")
        return email
    try:
        phone = normalize_phone(raw)
    except ValueError:
        raise ValueError("Write a mobile number or email")
    if not phone or not PHONE_RE.fullmatch(phone):
        raise ValueError("Write a mobile number or email")
    return phone


class SignupIn(BaseModel):
    name: str = Field(max_length=120)
    login: str
    password: str = Field(min_length=8, max_length=128)
    shop_name: str = Field(max_length=120)
    business_type: str = Field(default="", max_length=40)

    @field_validator("name", "shop_name", "business_type", mode="before")
    @classmethod
    def _squash(cls, v):
        return squash_spaces(v)

    @field_validator("login", mode="before")
    @classmethod
    def _login(cls, v):
        return canonical_login(v)

    @field_validator("name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("Write your name")
        return v

    @field_validator("shop_name")
    @classmethod
    def _shop_name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("Write your shop name")
        return v


class LoginIn(BaseModel):
    login: str
    password: str

    @field_validator("login", mode="before")
    @classmethod
    def _login(cls, v):
        return canonical_login(v)


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class PasswordChangeIn(BaseModel):
    current: str
    password: str = Field(min_length=8, max_length=128)


class ShopCreateIn(BaseModel):
    name: str = Field(max_length=120)
    business_type: str = Field(default="", max_length=40)

    @field_validator("name", "business_type", mode="before")
    @classmethod
    def _squash(cls, v):
        return squash_spaces(v)

    @field_validator("name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("Write your shop name")
        return v


class AuthUserOut(BaseModel):
    id: int
    name: str
    login: str


class AuthShopOut(BaseModel):
    id: int
    name: str
    slug: str
    logo: str

    model_config = ConfigDict(from_attributes=True)


class MeOut(BaseModel):
    user: AuthUserOut
    shops: list[AuthShopOut]


class PasswordLinkInfo(BaseModel):
    name: str
    login: str
