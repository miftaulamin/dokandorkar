from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import Date, cast, delete, func, or_, select, update
from sqlalchemy.orm import Session

from ..categories import category_names, resolve_category
from ..db import get_db
from ..deps import get_merchant_id
from ..inventory import change_stock, held_subquery, lock_products
from ..models import Order, OrderItem, Product, StockMovement
from ..schemas import (
    BulkAction,
    BulkResult,
    ProductCounts,
    ProductCreate,
    ProductDay,
    ProductList,
    ProductOrderRow,
    ProductOut,
    ProductOverview,
    ProductPieces,
    ProductRow,
    ProductUpdate,
    StatusUpdate,
    slugify,
)
from .stock import _one_item, _status_cond

router = APIRouter(prefix="/api/products", tags=["products"])

SORT_COLUMNS = {
    "date": Product.created_at,
    "name": func.lower(Product.name),
    "price": Product.price,
    "status": Product.status,
    "category": Product.category,
}


def _get_or_404(db: Session, product_id: int, merchant_id: int) -> Product:
    product = db.execute(
        select(Product).where(Product.id == product_id, Product.merchant_id == merchant_id)
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def _unique_slug(db: Session, merchant_id: int, base: str, exclude_id: int | None = None) -> str:
    base = slugify(base)
    slug, n = base, 2
    while True:
        stmt = select(Product.id).where(Product.merchant_id == merchant_id, Product.slug == slug)
        if exclude_id is not None:
            stmt = stmt.where(Product.id != exclude_id)
        if db.execute(stmt).first() is None:
            return slug
        slug = f"{base}-{n}"
        n += 1


@router.get("", response_model=ProductList)
def list_products(
    q: str = "",
    category: str = "All",
    status: Literal["all", "published", "draft", "low", "out"] = "all",
    sort: Literal["default", "date", "name", "price", "stock", "status", "category"] = "default",
    direction: Literal["asc", "desc"] = Query("asc", alias="dir"),
    page: int = Query(1, ge=1),
    per: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    held = held_subquery(merchant_id)
    held_qty = func.coalesce(held.c.qty, 0)
    available = Product.stock - held_qty
    query = (
        select(Product, held_qty)
        .select_from(Product)
        .outerjoin(held, held.c.product_id == Product.id)
        .where(Product.merchant_id == merchant_id)
    )

    term = q.strip()
    if term:
        pattern = f"%{term}%"
        query = query.where(
            or_(
                Product.name.ilike(pattern),
                Product.brand.ilike(pattern),
                Product.category.ilike(pattern),
                Product.bn.ilike(pattern),
            )
        )
    if category and category != "All":
        query = query.where(Product.category == category)

    # Counted before the status filter, so each number is what that filter would show.
    crow = db.execute(
        query.with_only_columns(
            func.count(),
            func.count().filter(Product.status == "published"),
            func.count().filter(_status_cond("low", available)),
            func.count().filter(_status_cond("out", available)),
        )
    ).one()
    counts = ProductCounts(
        all=crow[0], shown=crow[1], hidden=crow[0] - crow[1], low=crow[2], out=crow[3]
    )
    total = {
        "all": counts.all,
        "published": counts.shown,
        "draft": counts.hidden,
        "low": counts.low,
        "out": counts.out,
    }[status]
    if status in ("low", "out"):
        query = query.where(_status_cond(status, available))
    elif status != "all":
        query = query.where(Product.status == status)

    pages = max(1, (total + per - 1) // per)
    page = min(page, pages)

    if sort == "default":
        order = (Product.id.desc(),)
    else:
        col = available if sort == "stock" else SORT_COLUMNS[sort]
        up = direction == "asc"
        # Imported products share one created_at, so the id has to follow the direction.
        by_id = Product.id.asc() if sort == "date" and up else Product.id.desc()
        order = (col.asc() if up else col.desc(), by_id)

    items = []
    for product, kept in db.execute(
        query.order_by(*order).offset((page - 1) * per).limit(per)
    ).all():
        row = ProductRow.model_validate(product)
        row.held = int(kept)
        row.available = product.stock - row.held
        items.append(row)
    brands = db.scalars(
        select(Product.brand)
        .where(Product.merchant_id == merchant_id, Product.brand != "")
        .distinct()
        .order_by(Product.brand)
    ).all()

    return ProductList(
        items=items,
        total=total,
        page=page,
        per=per,
        pages=pages,
        counts=counts,
        categories=category_names(db, merchant_id),
        brands=list(brands),
    )


@router.get("/{product_id}", response_model=ProductOut)
def get_product(
    product_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _get_or_404(db, product_id, merchant_id)


@router.get("/{product_id}/overview", response_model=ProductOverview)
def product_overview(
    product_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    product = _one_item(db, merchant_id, product_id)

    base = (
        select(
            func.coalesce(func.sum(OrderItem.qty).filter(Order.status == "pending"), 0),
            func.coalesce(func.sum(OrderItem.qty).filter(Order.status == "confirmed"), 0),
            func.coalesce(func.sum(OrderItem.qty).filter(Order.status == "shipped"), 0),
            func.coalesce(func.sum(OrderItem.qty).filter(Order.status == "delivered"), 0),
            func.coalesce(func.sum(OrderItem.qty).filter(Order.status == "returned"), 0),
            func.coalesce(
                func.sum(OrderItem.price * OrderItem.qty).filter(Order.status == "delivered"), 0
            ),
            func.count(func.distinct(Order.id)),
        )
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.merchant_id == merchant_id, OrderItem.product_id == product_id)
    )
    row = db.execute(base).one()
    pieces = ProductPieces(
        waiting=int(row[0] or 0),
        pack=int(row[1] or 0),
        courier=int(row[2] or 0),
        delivered=int(row[3] or 0),
        came_back=int(row[4] or 0),
    )
    earned = int(row[5] or 0)
    orders_total = int(row[6] or 0)

    dhaka_date = cast(func.timezone("Asia/Dhaka", Order.created_at), Date)
    today = datetime.now(timezone(timedelta(hours=6))).date()
    start = today - timedelta(days=29)
    day_rows = db.execute(
        select(dhaka_date, func.coalesce(func.sum(OrderItem.qty), 0))
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.merchant_id == merchant_id,
            OrderItem.product_id == product_id,
            Order.status.in_(("shipped", "delivered")),
            dhaka_date >= start,
            dhaka_date <= today,
        )
        .group_by(dhaka_date)
    ).all()
    by_day = {d: int(q or 0) for d, q in day_rows}
    days = [
        ProductDay(date=(start + timedelta(days=i)).isoformat(), qty=by_day.get(start + timedelta(days=i), 0))
        for i in range(30)
    ]

    order_rows = db.execute(
        select(
            Order.id,
            Order.order_no,
            Order.customer_name,
            Order.status,
            Order.created_at,
            func.coalesce(func.sum(OrderItem.qty), 0),
            func.coalesce(func.sum(OrderItem.price * OrderItem.qty), 0),
        )
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.merchant_id == merchant_id, OrderItem.product_id == product_id)
        .group_by(
            Order.id, Order.order_no, Order.customer_name, Order.status, Order.created_at
        )
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(6)
    ).all()
    orders = [
        ProductOrderRow(
            id=oid,
            order_no=order_no,
            customer_name=customer_name,
            status=status,
            created_at=created_at,
            qty=int(qty or 0),
            amount=int(amount or 0),
        )
        for oid, order_no, customer_name, status, created_at, qty, amount in order_rows
    ]

    return ProductOverview(
        product=product,
        pieces=pieces,
        earned=earned,
        days=days,
        orders=orders,
        orders_total=orders_total,
    )


@router.post("", response_model=ProductOut, status_code=201)
def create_product(
    payload: ProductCreate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    data = payload.model_dump()
    data["slug"] = _unique_slug(db, merchant_id, data["slug"])
    data["category"] = resolve_category(db, merchant_id, data["category"])
    product = Product(merchant_id=merchant_id, **data)
    db.add(product)
    if int(product.stock or 0) > 0:
        db.flush()
        db.add(
            StockMovement(
                merchant_id=merchant_id,
                product_id=product.id,
                product_name=product.name,
                delta=int(product.stock),
                stock_before=0,
                stock_after=int(product.stock),
                reason="opening",
            )
        )
    db.commit()
    db.refresh(product)
    return product


@router.put("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    product = _get_or_404(db, product_id, merchant_id)
    data = payload.model_dump()
    new_stock = data.pop("stock")
    if data["slug"] != product.slug:
        data["slug"] = _unique_slug(db, merchant_id, data["slug"], exclude_id=product_id)
    data["category"] = resolve_category(db, merchant_id, data["category"])
    if new_stock is not None and new_stock != int(product.stock or 0):
        product = lock_products(db, merchant_id, [product_id])[product_id]
        change_stock(
            db, product, new_stock - int(product.stock or 0), "correction", "Edited on product page"
        )
    for key, value in data.items():
        setattr(product, key, value)
    db.commit()
    db.refresh(product)
    return product


@router.delete("/{product_id}", status_code=204)
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    product = _get_or_404(db, product_id, merchant_id)
    db.delete(product)
    db.commit()
    return Response(status_code=204)


@router.patch("/{product_id}/status", response_model=ProductOut)
def set_product_status(
    product_id: int,
    payload: StatusUpdate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    product = _get_or_404(db, product_id, merchant_id)
    product.status = payload.status
    db.commit()
    db.refresh(product)
    return product


@router.post("/bulk", response_model=BulkResult)
def bulk_products(
    payload: BulkAction,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    if payload.action == "delete":
        result = db.execute(
            delete(Product).where(
                Product.merchant_id == merchant_id, Product.id.in_(payload.ids)
            )
        )
    else:
        new_status = "published" if payload.action == "publish" else "draft"
        result = db.execute(
            update(Product)
            .where(Product.merchant_id == merchant_id, Product.id.in_(payload.ids))
            .values(status=new_status, updated_at=func.now())
        )
    db.commit()
    return BulkResult(affected=result.rowcount or 0)
