from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    literal_column,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Merchant(Base):
    __tablename__ = "merchants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    tagline: Mapped[str] = mapped_column(String(160), server_default=text("''"), default="")
    logo: Mapped[str] = mapped_column(String(500), server_default=text("''"), default="")
    phone: Mapped[str] = mapped_column(String(20), server_default=text("''"), default="")
    whatsapp: Mapped[str] = mapped_column(String(20), server_default=text("''"), default="")
    email: Mapped[str] = mapped_column(String(200), server_default=text("''"), default="")
    address: Mapped[str] = mapped_column(String(500), server_default=text("''"), default="")
    hours: Mapped[str] = mapped_column(String(160), server_default=text("''"), default="")
    icon: Mapped[str] = mapped_column(String(500), server_default=text("''"), default="")
    business_type: Mapped[str] = mapped_column(String(40), server_default=text("''"), default="")
    language: Mapped[str] = mapped_column(String(2), server_default=text("'bn'"), default="bn")
    show_sold: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    ask_email: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    promo_box: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    policy_tick: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    banners: Mapped[dict] = mapped_column(
        JSONB,
        server_default=literal_column("'{\"main\":[],\"side\":null}'::jsonb"),
        default=lambda: {"main": [], "side": None},
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("status IN ('draft','published')", name="ck_products_status"),
        CheckConstraint("price > 0", name="ck_products_price_positive"),
        CheckConstraint("stock >= 0", name="ck_products_stock_nonnegative"),
        CheckConstraint("low_stock_at >= 0", name="ck_products_low_stock_at_nonnegative"),
        UniqueConstraint("merchant_id", "slug", name="uq_products_merchant_slug"),
        Index("ix_products_merchant_status", "merchant_id", "status"),
        Index("ix_products_merchant_category", "merchant_id", "category"),
        Index(
            "ix_products_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    bn: Mapped[str] = mapped_column(String(200), server_default=text("''"), default="")
    brand: Mapped[str] = mapped_column(String(120), server_default=text("''"), default="")
    category: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    description: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    price: Mapped[int] = mapped_column(Integer)
    compare_price: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    stock: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    low_stock_at: Mapped[int] = mapped_column(Integer, server_default="3", default=3)
    status: Mapped[str] = mapped_column(String(12), server_default="draft", default="draft")
    emoji: Mapped[str] = mapped_column(String(16), server_default="🛍️", default="🛍️")
    bg: Mapped[str] = mapped_column(String(16), server_default="#f0edff", default="#f0edff")
    img: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    photos: Mapped[list] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    variants: Mapped[list] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    slug: Mapped[str] = mapped_column(String(220))
    seo_title: Mapped[str] = mapped_column(String(200), server_default=text("''"), default="")
    seo_desc: Mapped[str] = mapped_column(String(400), server_default=text("''"), default="")
    featured: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("merchant_id", "slug", name="uq_categories_merchant_slug"),
        Index("uq_categories_merchant_name", "merchant_id", text("lower(name)"), unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    bn: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    slug: Mapped[str] = mapped_column(String(100))
    img: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    position: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    visible: Mapped[bool] = mapped_column(Boolean, server_default="true", default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


ORDER_STATUSES = ("pending", "confirmed", "shipped", "delivered", "cancelled", "returned")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','confirmed','shipped','delivered','cancelled','returned')",
            name="ck_orders_status",
        ),
        CheckConstraint("total >= 0", name="ck_orders_total_nonnegative"),
        UniqueConstraint("merchant_id", "order_no", name="uq_orders_merchant_order_no"),
        UniqueConstraint(
            "merchant_id", "request_key", name="uq_orders_merchant_request_key"
        ),
        Index("ix_orders_merchant_status", "merchant_id", "status"),
        Index("ix_orders_merchant_created", "merchant_id", "created_at"),
        Index(
            "ix_orders_customer_name_trgm",
            "customer_name",
            postgresql_using="gin",
            postgresql_ops={"customer_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), index=True
    )
    order_no: Mapped[str] = mapped_column(String(20))
    customer_name: Mapped[str] = mapped_column(String(120))
    customer_phone: Mapped[str] = mapped_column(String(20))
    customer_email: Mapped[str] = mapped_column(
        String(200), server_default=text("''"), default=""
    )
    customer_address: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    city: Mapped[str] = mapped_column(String(60), server_default=text("''"), default="")
    note: Mapped[str] = mapped_column(String(300), server_default=text("''"), default="")
    request_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(12), server_default="pending", default="pending")
    payment_method: Mapped[str] = mapped_column(String(20), server_default="cod", default="cod")
    subtotal: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    delivery_fee: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    discount: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    total: Mapped[int] = mapped_column(Integer)
    paid_amount: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    merchant_note: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    events: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.id", lazy="selectin"
    )

    @property
    def restockable(self) -> int:
        if self.status not in ("returned", "cancelled"):
            return 0
        return sum(int(i.deducted_qty or 0) for i in self.items if i.product_id is not None)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("deducted_qty >= 0", name="ck_order_items_deducted_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    variant: Mapped[str] = mapped_column(String(120), server_default=text("''"), default="")
    image: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    price: Mapped[int] = mapped_column(Integer)
    qty: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    deducted_qty: Mapped[int] = mapped_column(Integer, server_default="0", default=0)

    order: Mapped["Order"] = relationship(back_populates="items")


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        Index("ix_stock_movements_merchant_created", "merchant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    product_name: Mapped[str] = mapped_column(String(200))
    delta: Mapped[int] = mapped_column(Integer)
    stock_before: Mapped[int] = mapped_column(Integer)
    stock_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(20), server_default="correction", default="correction")
    note: Mapped[str] = mapped_column(String(240), server_default=text("''"), default="")
    order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeliverySettings(Base):
    __tablename__ = "delivery_settings"

    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), primary_key=True
    )
    mode: Mapped[str] = mapped_column(String(12), server_default="custom", default="custom")
    from_district: Mapped[str] = mapped_column(String(80), server_default=text("''"), default="")
    weight_g: Mapped[int] = mapped_column(Integer, server_default="500", default=500)
    same_fee: Mapped[int] = mapped_column(Integer, server_default="60", default=60)
    other_fee: Mapped[int] = mapped_column(Integer, server_default="120", default=120)
    special: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"), default=list)
    fixes: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), default=dict)
    free_over: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    same_days: Mapped[str] = mapped_column(String(40), server_default=text("''"), default="")
    other_days: Mapped[str] = mapped_column(String(40), server_default=text("''"), default="")


class CourierRate(Base):
    __tablename__ = "courier_rates"
    __table_args__ = (
        UniqueConstraint(
            "courier", "from_district", "weight_g", "lane", name="uq_courier_rates_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    courier: Mapped[str] = mapped_column(String(20), server_default="steadfast", default="steadfast")
    from_district: Mapped[str] = mapped_column(String(80))
    weight_g: Mapped[int] = mapped_column(Integer)
    lane: Mapped[str] = mapped_column(String(30))
    charge: Mapped[int] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), default=func.now()
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="ck_users_contact"),
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("phone", name="uq_users_phone"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    password_hash: Mapped[str] = mapped_column(
        String(300), server_default=text("''"), default=""
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShopMember(Base):
    __tablename__ = "shop_members"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(12), server_default="owner", default="owner")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PasswordLink(Base):
    __tablename__ = "password_links"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LoginFailure(Base):
    __tablename__ = "login_failures"
    __table_args__ = (Index("ix_login_failures_login_created", "login", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(200))
    ip: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
