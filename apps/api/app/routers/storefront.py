from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..districts import DISTRICTS
from ..inventory import OUT_STATUSES, held_subquery, lock_products
from ..models import Category, DeliverySettings, Merchant, Order, OrderItem, Product
from ..schemas import (
    StoreCategoryOut,
    StoreDeliveryOut,
    StoreOptionOut,
    StoreOrderIn,
    StoreOrderItemOut,
    StoreOrderOut,
    StoreProductDetailOut,
    StoreProductList,
    StoreProductOut,
    StoreQuoteOut,
    StoreShopOut,
    clean_banners,
)
from .delivery import _settings_dict, district_fees, quote_for

router = APIRouter(prefix="/api/store", tags=["store"])


def _merchant_or_404(db: Session, shop: str) -> Merchant:
    merchant = db.scalar(select(Merchant).where(Merchant.slug == shop))
    if merchant is None:
        raise HTTPException(status_code=404, detail="Shop not found")
    return merchant


def _lock_merchant_or_404(db: Session, shop: str) -> Merchant:
    merchant = db.execute(
        select(Merchant).where(Merchant.slug == shop).with_for_update()
    ).scalar_one_or_none()
    if merchant is None:
        raise HTTPException(status_code=404, detail="Shop not found")
    return merchant


def _txt(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _product_image(product: Product) -> str:
    image = _txt(product.img)
    if image:
        return image
    photos = product.photos if isinstance(product.photos, list) else []
    for photo in photos:
        candidate = _txt(photo)
        if candidate:
            return candidate
    return ""


def _product_photos(product: Product) -> list[str]:
    photos: list[str] = []
    candidates = [product.img]
    if isinstance(product.photos, list):
        candidates.extend(product.photos)
    for candidate in candidates:
        value = _txt(candidate)
        if value and value not in photos:
            photos.append(value)
    return photos


def _options(product: Product) -> list[dict]:
    variants = product.variants if isinstance(product.variants, list) else []
    options: list[dict] = []
    seen: set[str] = set()
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        name = _txt(variant.get("name"))
        if not name or name in seen:
            continue
        seen.add(name)
        raw_price = variant.get("price")
        if isinstance(raw_price, (int, float)) and not isinstance(raw_price, bool) and raw_price > 0:
            price = int(raw_price)
        else:
            price = int(product.price)
        options.append({"name": name, "price": price, "img": _txt(variant.get("img"))})
    return options


def _clamp_qty(value) -> int:
    return max(0, min(20, int(value or 0)))


def _out_subquery(merchant_id: int):
    return (
        select(
            OrderItem.product_id.label("product_id"),
            func.sum(OrderItem.qty).label("qty"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.merchant_id == merchant_id,
            Order.status.in_(OUT_STATUSES),
            OrderItem.product_id.is_not(None),
        )
        .group_by(OrderItem.product_id)
        .subquery()
    )


def _bestseller_ids(db: Session, merchant_id: int) -> set[int]:
    out = _out_subquery(merchant_id)
    rows = db.scalars(
        select(out.c.product_id)
        .where(out.c.qty >= 1)
        .order_by(out.c.qty.desc(), out.c.product_id.asc())
        .limit(8)
    ).all()
    return {int(pid) for pid in rows}


def _category_map(db: Session, merchant_id: int) -> dict[str, Category]:
    rows = db.scalars(select(Category).where(Category.merchant_id == merchant_id)).all()
    return {_txt(c.name).lower(): c for c in rows}


def _store_product(
    product: Product,
    held_qty,
    sold_qty,
    bestseller_ids: set[int],
    categories: dict[str, Category],
    show_sold: bool,
) -> StoreProductOut:
    options = _options(product)
    category = categories.get(_txt(product.category).lower())
    category_slug = category.slug if category is not None and category.visible else ""
    compare_price = int(product.compare_price or 0)
    if compare_price <= int(product.price):
        compare_price = 0
    available = int(product.stock or 0) - int(held_qty or 0)
    return StoreProductOut(
        id=product.id,
        slug=product.slug,
        name=product.name,
        bn=product.bn or "",
        brand=product.brand or "",
        category=product.category or "",
        category_slug=category_slug,
        price=int(product.price),
        compare_price=compare_price,
        img=_product_image(product),
        featured=bool(product.featured),
        bestseller=product.id in bestseller_ids,
        has_options=bool(options),
        max_qty=_clamp_qty(available),
        sold=int(sold_qty or 0) if show_sold else None,
    )


@router.get("/{shop}", response_model=StoreShopOut)
def get_store_shop(shop: str, db: Session = Depends(get_db)):
    merchant = _merchant_or_404(db, shop)
    categories = db.scalars(
        select(Category)
        .where(Category.merchant_id == merchant.id, Category.visible.is_(True))
        .order_by(Category.position, Category.name)
    ).all()
    counts = {
        name: int(count)
        for name, count in db.execute(
            select(Product.category, func.count())
            .where(Product.merchant_id == merchant.id, Product.status == "published")
            .group_by(Product.category)
        ).all()
    }
    fallback_images: dict[str, str] = {}
    product_rows = db.execute(
        select(Product.category, Product.img, Product.photos)
        .where(Product.merchant_id == merchant.id, Product.status == "published")
        .order_by(Product.created_at.desc(), Product.id.desc())
    ).all()
    for category_name, img, photos in product_rows:
        key = _txt(category_name).lower()
        if key in fallback_images:
            continue
        image = _txt(img)
        if not image and isinstance(photos, list):
            for photo in photos:
                candidate = _txt(photo)
                if candidate:
                    image = candidate
                    break
        if image:
            fallback_images[key] = image

    items = []
    for category in categories:
        count = counts.get(category.name, 0)
        if count <= 0:
            continue
        items.append(
            StoreCategoryOut(
                name=category.name,
                bn=category.bn or "",
                slug=category.slug,
                img=_txt(category.img) or fallback_images.get(_txt(category.name).lower(), ""),
                count=count,
            )
        )

    settings = _settings_dict(db.get(DeliverySettings, merchant.id))
    return StoreShopOut(
        slug=merchant.slug,
        name=merchant.name,
        tagline=merchant.tagline or "",
        logo=merchant.logo or "",
        icon=merchant.icon or "",
        phone=merchant.phone or "",
        whatsapp=merchant.whatsapp or "",
        email=merchant.email or "",
        address=merchant.address or "",
        hours=merchant.hours or "",
        language=merchant.language or "bn",
        ask_email=bool(merchant.ask_email),
        banners=clean_banners(merchant.banners),
        categories=items,
        delivery=StoreDeliveryOut(
            free_over=int(settings["free_over"] or 0),
            from_district=settings["from_district"] or "",
            same_days=settings["same_days"] or "",
            other_days=settings["other_days"] or "",
        ),
        districts=list(DISTRICTS),
        district_fees=district_fees(db, merchant.id),
    )


@router.get("/{shop}/products", response_model=StoreProductList)
def list_store_products(shop: str, db: Session = Depends(get_db)):
    merchant = _merchant_or_404(db, shop)
    held = held_subquery(merchant.id)
    out = _out_subquery(merchant.id)
    held_qty = func.coalesce(held.c.qty, 0)
    out_qty = func.coalesce(out.c.qty, 0)
    rows = db.execute(
        select(Product, held_qty, out_qty)
        .select_from(Product)
        .outerjoin(held, held.c.product_id == Product.id)
        .outerjoin(out, out.c.product_id == Product.id)
        .where(Product.merchant_id == merchant.id, Product.status == "published")
        .order_by(Product.created_at.desc(), Product.id.desc())
    ).all()
    bestseller_ids = _bestseller_ids(db, merchant.id)
    categories = _category_map(db, merchant.id)
    items = [
        _store_product(product, kept, sold, bestseller_ids, categories, bool(merchant.show_sold))
        for product, kept, sold in rows
    ]
    return StoreProductList(items=items)


@router.get("/{shop}/products/{slug}", response_model=StoreProductDetailOut)
def get_store_product(shop: str, slug: str, db: Session = Depends(get_db)):
    merchant = _merchant_or_404(db, shop)
    product = db.scalar(
        select(Product).where(
            Product.merchant_id == merchant.id,
            Product.slug == slug,
            Product.status == "published",
        )
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    held = held_subquery(merchant.id)
    kept = db.scalar(
        select(func.coalesce(held.c.qty, 0))
        .select_from(held)
        .where(held.c.product_id == product.id)
    )
    out = _out_subquery(merchant.id)
    sold = db.scalar(
        select(func.coalesce(out.c.qty, 0))
        .select_from(out)
        .where(out.c.product_id == product.id)
    )
    bestseller_ids = _bestseller_ids(db, merchant.id)
    categories = _category_map(db, merchant.id)
    base = _store_product(
        product, kept, sold, bestseller_ids, categories, bool(merchant.show_sold)
    )
    return StoreProductDetailOut(
        **base.model_dump(),
        description=product.description or "",
        photos=_product_photos(product),
        options=[StoreOptionOut(**option) for option in _options(product)],
        seo_title=product.seo_title or "",
        seo_desc=product.seo_desc or "",
    )


@router.get("/{shop}/quote", response_model=StoreQuoteOut)
def get_store_quote(
    shop: str,
    district: str = Query(...),
    subtotal: int = Query(..., ge=0),
    db: Session = Depends(get_db),
):
    merchant = _merchant_or_404(db, shop)
    quote = quote_for(db, merchant.id, district, subtotal)
    return StoreQuoteOut(
        fee=quote.fee,
        normal_fee=quote.normal_fee,
        free=quote.free,
        days=quote.days,
    )


def _order_items_out(order: Order) -> list[StoreOrderItemOut]:
    return [
        StoreOrderItemOut(
            name=item.name,
            option=item.variant or "",
            image=item.image or "",
            price=int(item.price),
            qty=int(item.qty),
        )
        for item in order.items
    ]


def _order_out(order: Order, days: str) -> StoreOrderOut:
    return StoreOrderOut(
        order_no=order.order_no,
        name=order.customer_name,
        phone=order.customer_phone,
        district=order.city,
        address=order.customer_address,
        subtotal=int(order.subtotal or 0),
        delivery_fee=int(order.delivery_fee or 0),
        total=int(order.total or 0),
        days=days,
        items=_order_items_out(order),
    )


@router.post("/{shop}/orders", response_model=StoreOrderOut, status_code=201)
def create_store_order(
    shop: str,
    payload: StoreOrderIn,
    response: Response,
    db: Session = Depends(get_db),
):
    merchant = _lock_merchant_or_404(db, shop)

    existing = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.merchant_id == merchant.id,
            Order.request_key == payload.request_key,
        )
    )
    if existing is not None:
        response.status_code = 200
        try:
            days = quote_for(db, merchant.id, existing.city, int(existing.subtotal or 0)).days
        except HTTPException:
            days = ""
        return _order_out(existing, days)

    merged: dict[tuple[int, str], int] = {}
    keys: list[tuple[int, str]] = []
    for line in payload.items:
        key = (line.product_id, line.option)
        if key not in merged:
            merged[key] = line.qty
            keys.append(key)
        else:
            merged[key] += line.qty

    product_ids = [product_id for product_id, _ in keys]
    products = lock_products(db, merchant.id, product_ids)
    held = held_subquery(merchant.id)
    held_map = {
        int(pid): int(qty or 0)
        for pid, qty in db.execute(
            select(held.c.product_id, held.c.qty).where(held.c.product_id.in_(product_ids))
        ).all()
    }

    problems: list[dict] = []
    valid_lines: list[dict] = []
    for product_id, option in keys:
        qty = merged[(product_id, option)]
        product = products.get(product_id)
        if product is None or product.status != "published":
            problems.append(
                {"product_id": product_id, "option": option, "reason": "gone", "max_qty": 0}
            )
            continue
        available = int(product.stock or 0) - held_map.get(product_id, 0)
        options = _options(product)
        option_map = {item["name"]: item for item in options}
        if options:
            if not option or option not in option_map:
                problems.append(
                    {
                        "product_id": product_id,
                        "option": option,
                        "reason": "option",
                        "max_qty": _clamp_qty(available),
                    }
                )
                continue
            chosen = option_map[option]
            price = int(chosen["price"])
            image = chosen["img"] or _product_image(product)
        else:
            if option != "":
                problems.append(
                    {
                        "product_id": product_id,
                        "option": option,
                        "reason": "option",
                        "max_qty": _clamp_qty(available),
                    }
                )
                continue
            price = int(product.price)
            image = _product_image(product)
        valid_lines.append(
            {
                "product_id": product_id,
                "option": option,
                "qty": qty,
                "product": product,
                "price": price,
                "image": image,
            }
        )

    qty_by_product: dict[int, int] = {}
    for line in valid_lines:
        qty_by_product[line["product_id"]] = (
            qty_by_product.get(line["product_id"], 0) + line["qty"]
        )
    for line in valid_lines:
        product = line["product"]
        available = int(product.stock or 0) - held_map.get(line["product_id"], 0)
        if qty_by_product[line["product_id"]] > available:
            problems.append(
                {
                    "product_id": line["product_id"],
                    "option": line["option"],
                    "reason": "sold_out" if available <= 0 else "not_enough",
                    "max_qty": _clamp_qty(available),
                }
            )

    if problems:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "items",
                "message": "Some items in your bag need attention",
                "items": problems,
            },
        )

    subtotal = sum(line["price"] * line["qty"] for line in valid_lines)
    quote = quote_for(db, merchant.id, payload.district, subtotal)
    fee = int(quote.fee)
    total = subtotal + fee
    if total != payload.expected_total:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "price",
                "message": "The price has changed. Please check the new total and try again.",
                "subtotal": subtotal,
                "delivery_fee": fee,
                "total": total,
            },
        )

    numeric_numbers = db.scalars(
        select(Order.order_no)
        .where(Order.merchant_id == merchant.id)
        .where(Order.order_no.op("~")(r"^[0-9]+$"))
    ).all()
    next_no = max((int(number) for number in numeric_numbers), default=1000) + 1

    order = Order(
        merchant_id=merchant.id,
        order_no=str(next_no),
        customer_name=payload.name,
        customer_phone=payload.phone,
        customer_email=payload.email,
        customer_address=payload.address,
        city=payload.district,
        note=payload.note,
        request_key=payload.request_key,
        status="pending",
        payment_method="cod",
        subtotal=subtotal,
        delivery_fee=fee,
        discount=0,
        total=total,
        events=[{"label": "Order placed", "at": datetime.now(timezone.utc).isoformat()}],
        items=[
            OrderItem(
                product_id=line["product_id"],
                name=line["product"].name,
                variant=line["option"],
                image=line["image"],
                price=line["price"],
                qty=line["qty"],
                deducted_qty=0,
            )
            for line in valid_lines
        ],
    )
    db.add(order)
    db.commit()
    return _order_out(order, quote.days)
