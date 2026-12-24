from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..categories import category_names
from ..db import get_db
from ..deps import get_merchant_id
from ..inventory import change_stock, held_subquery, lock_products, sold_subquery
from ..models import Order, Product, StockMovement
from ..schemas import (
    StockAdjustIn,
    StockCounts,
    StockItemOut,
    StockList,
    StockMovementList,
    StockMovementOut,
    StockReason,
    StockSettingsIn,
    StockSummary,
    StockUpdateIn,
    StockUpdateOut,
)

router = APIRouter(prefix="/api/stock", tags=["stock"])

SortKey = Literal["priority", "stock_asc", "stock_desc", "name", "name_desc", "value_desc", "value_asc"]
StatusFilter = Literal["all", "in", "low", "out"]
MAX_STOCK = 10_000_000


def _filter_conds(merchant_id: int, q: str, category: str) -> list:
    conds: list = [Product.merchant_id == merchant_id]
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        conds.append(
            or_(
                Product.name.ilike(pattern),
                Product.brand.ilike(pattern),
                Product.category.ilike(pattern),
            )
        )
    if category and category != "All":
        conds.append(Product.category == category)
    return conds


def _stock_item(product: Product, held, sold) -> StockItemOut:
    item = StockItemOut.model_validate(product)
    item.held = int(held or 0)
    item.available = int(product.stock or 0) - item.held
    item.sold_30d = int(sold or 0)
    return item


def _status_cond(status: str, available):
    if status == "out":
        return available <= 0
    if status == "low":
        return (available > 0) & (available <= Product.low_stock_at)
    if status == "in":
        return available > Product.low_stock_at
    return None


def _one_item(db: Session, merchant_id: int, product_id: int) -> StockItemOut:
    held = held_subquery(merchant_id)
    sold = sold_subquery(merchant_id)
    row = db.execute(
        select(Product, func.coalesce(held.c.qty, 0), func.coalesce(sold.c.qty, 0))
        .outerjoin(held, held.c.product_id == Product.id)
        .outerjoin(sold, sold.c.product_id == Product.id)
        .where(Product.id == product_id, Product.merchant_id == merchant_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return _stock_item(*row)


@router.get("", response_model=StockList)
def list_stock(
    q: str = "",
    category: str = "All",
    status: StatusFilter = "all",
    sort: SortKey = "priority",
    page: int = Query(1, ge=1),
    per: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    held = held_subquery(merchant_id)
    sold = sold_subquery(merchant_id)
    held_qty = func.coalesce(held.c.qty, 0)
    available = Product.stock - held_qty

    base = _filter_conds(merchant_id, q, category)
    status_cond = _status_cond(status, available)
    conds = base + ([status_cond] if status_cond is not None else [])
    joined = (
        select(Product)
        .outerjoin(held, held.c.product_id == Product.id)
    )

    total = db.scalar(select(func.count()).select_from(joined.where(*conds).subquery())) or 0
    pages = max(1, (total + per - 1) // per)
    page = min(page, pages)

    crow = db.execute(
        select(
            func.count(),
            func.count().filter(available > Product.low_stock_at),
            func.count().filter((available > 0) & (available <= Product.low_stock_at)),
            func.count().filter(available <= 0),
        )
        .select_from(Product)
        .outerjoin(held, held.c.product_id == Product.id)
        .where(*base)
    ).one()
    counts = StockCounts(
        all=crow[0] or 0, in_stock=crow[1] or 0, low=crow[2] or 0, out=crow[3] or 0
    )

    srow = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Product.stock), 0),
            func.coalesce(func.sum(held_qty), 0),
            func.count().filter((available > 0) & (available <= Product.low_stock_at)),
            func.count().filter(available <= 0),
            func.coalesce(func.sum(Product.price * Product.stock), 0),
        )
        .select_from(Product)
        .outerjoin(held, held.c.product_id == Product.id)
        .where(Product.merchant_id == merchant_id)
    ).one()
    summary = StockSummary(
        products=srow[0] or 0,
        units=int(srow[1] or 0),
        held=int(srow[2] or 0),
        low=srow[3] or 0,
        out=srow[4] or 0,
        value=int(srow[5] or 0),
    )

    priority = case(
        (available <= 0, 0), (available <= Product.low_stock_at, 1), else_=2
    )
    order_map = {
        "priority": (priority, available.asc(), Product.id.desc()),
        "stock_asc": (available.asc(), Product.id.desc()),
        "stock_desc": (available.desc(), Product.id.desc()),
        "name": (func.lower(Product.name).asc(), Product.id.desc()),
        "name_desc": (func.lower(Product.name).desc(), Product.id.desc()),
        "value_desc": ((Product.price * Product.stock).desc(), Product.id.desc()),
        "value_asc": ((Product.price * Product.stock).asc(), Product.id.desc()),
    }
    rows = db.execute(
        select(Product, held_qty, func.coalesce(sold.c.qty, 0))
        .outerjoin(held, held.c.product_id == Product.id)
        .outerjoin(sold, sold.c.product_id == Product.id)
        .where(*conds)
        .order_by(*order_map[sort])
        .offset((page - 1) * per)
        .limit(per)
    ).all()

    return StockList(
        items=[_stock_item(*row) for row in rows],
        total=total,
        page=page,
        per=per,
        pages=pages,
        counts=counts,
        summary=summary,
        categories=category_names(db, merchant_id),
    )


@router.get("/movements", response_model=StockMovementList)
def list_movements(
    product_id: int | None = None,
    reason: StockReason | None = None,
    page: int = Query(1, ge=1),
    per: int = Query(8, ge=1, le=50),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    conds: list = [StockMovement.merchant_id == merchant_id]
    if product_id is not None:
        conds.append(StockMovement.product_id == product_id)
    if reason:
        conds.append(StockMovement.reason == reason)
    total = db.scalar(select(func.count()).select_from(StockMovement).where(*conds)) or 0
    pages = max(1, (total + per - 1) // per)
    page = min(page, pages)
    rows = db.execute(
        select(StockMovement, Order.order_no)
        .outerjoin(Order, Order.id == StockMovement.order_id)
        .where(*conds)
        .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
        .offset((page - 1) * per)
        .limit(per)
    ).all()
    items = []
    for movement, order_no in rows:
        out = StockMovementOut.model_validate(movement)
        out.order_no = order_no
        items.append(out)
    return StockMovementList(items=items, total=total, page=page, per=per, pages=pages)


def _adjust(
    db: Session, merchant_id: int, product_id: int, mode: str, qty: int, reason: str, note: str
) -> StockUpdateOut:
    product = lock_products(db, merchant_id, [product_id]).get(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    before = int(product.stock or 0)
    if mode == "add":
        new = before + qty
    elif mode == "remove":
        if qty > before:
            raise HTTPException(status_code=409, detail=f"Only {before} on hand")
        new = before - qty
    else:
        new = qty
    if new > MAX_STOCK:
        raise HTTPException(status_code=422, detail="Stock cannot be more than 10,000,000")
    movement = None
    if new != before:
        movement = change_stock(db, product, new - before, reason, note)
        db.commit()
        db.refresh(movement)
    return StockUpdateOut(
        product=_one_item(db, merchant_id, product_id),
        movement=StockMovementOut.model_validate(movement) if movement is not None else None,
    )


@router.post("/{product_id}/adjust", response_model=StockUpdateOut)
def adjust_stock(
    product_id: int,
    payload: StockAdjustIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _adjust(
        db, merchant_id, product_id, payload.mode, payload.qty, payload.reason, payload.note
    )


@router.patch("/{product_id}", response_model=StockUpdateOut)
def update_stock(
    product_id: int,
    payload: StockUpdateIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _adjust(db, merchant_id, product_id, "set", payload.stock, "correction", payload.note)


@router.patch("/{product_id}/settings", response_model=StockItemOut)
def update_stock_settings(
    product_id: int,
    payload: StockSettingsIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    product = db.execute(
        select(Product).where(Product.id == product_id, Product.merchant_id == merchant_id)
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    product.low_stock_at = payload.low_stock_at
    db.commit()
    return _one_item(db, merchant_id, product_id)
