from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..deps import get_merchant_id
from ..inventory import apply_order_status, restock_order, sync_order_line
from ..models import ORDER_STATUSES, Order, OrderItem, Product
from ..schemas import (
    OrderCounts,
    OrderDeliveryIn,
    OrderItemAddIn,
    OrderItemUpdateIn,
    OrderList,
    OrderNoteIn,
    OrderOut,
    OrderPaidIn,
    OrderPaymentIn,
    OrderStatusUpdate,
    OrderSummary,
    OrderTodo,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])

STATUS_EVENT_LABELS = {
    "pending": "Order placed",
    "confirmed": "Order confirmed",
    "shipped": "Marked as shipped",
    "delivered": "Delivered — COD collected",
    "cancelled": "Order cancelled",
    "returned": "Parcel returned",
}

SortKey = Literal[
    "newest", "oldest", "total_desc", "total_asc", "name_asc", "name_desc", "status_asc", "status_desc"
]
StatusFilter = Literal[
    "all", "pending", "confirmed", "shipped", "delivered", "cancelled", "returned", "money", "putback"
]

MONEY_CONDS = (Order.status == "delivered", Order.paid_amount != Order.total)
PUTBACK_CONDS = (
    Order.status.in_(("cancelled", "returned")),
    select(OrderItem.id)
    .where(
        OrderItem.order_id == Order.id,
        OrderItem.deducted_qty > 0,
        OrderItem.product_id.is_not(None),
    )
    .exists(),
)

# Status sorts along the path of an order, not by the alphabet.
STATUS_STEP = case(
    {"pending": 0, "confirmed": 1, "shipped": 2, "delivered": 3, "returned": 4, "cancelled": 5},
    value=Order.status,
    else_=6,
)
NAME_KEY = func.lower(func.trim(Order.customer_name))

SORT_MAP = {
    "newest": (Order.created_at.desc(), Order.id.desc()),
    "oldest": (Order.created_at.asc(), Order.id.asc()),
    "total_desc": (Order.total.desc(), Order.id.desc()),
    "total_asc": (Order.total.asc(), Order.id.desc()),
    "name_asc": (NAME_KEY.asc(), Order.created_at.desc(), Order.id.desc()),
    "name_desc": (NAME_KEY.desc(), Order.created_at.desc(), Order.id.desc()),
    "status_asc": (STATUS_STEP.asc(), Order.created_at.desc(), Order.id.desc()),
    "status_desc": (STATUS_STEP.desc(), Order.created_at.desc(), Order.id.desc()),
}


def _search_conds(merchant_id: int, q: str) -> list:
    conds: list = [Order.merchant_id == merchant_id]
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        conds.append(
            or_(
                Order.order_no.ilike(pattern),
                Order.customer_name.ilike(pattern),
                Order.customer_phone.ilike(pattern),
                Order.city.ilike(pattern),
            )
        )
    return conds


def _get_or_404(db: Session, order_id: int, merchant_id: int) -> Order:
    order = db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.merchant_id == merchant_id)
    ).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def _lock_order(db: Session, order_id: int, merchant_id: int) -> Order:
    order = db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.merchant_id == merchant_id)
        .with_for_update(of=Order)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


def _get_item(order: Order, item_id: int) -> OrderItem:
    for item in order.items:
        if item.id == item_id:
            return item
    raise HTTPException(status_code=404, detail="Order item not found")


def _add_event(order: Order, label: str) -> None:
    events = list(order.events or [])
    events.append({"label": label, "at": datetime.now(timezone.utc).isoformat()})
    order.events = events


def _recalc(order: Order) -> None:
    order.subtotal = sum(int(i.price) * int(i.qty) for i in order.items)
    order.total = max(0, order.subtotal + int(order.delivery_fee) - int(order.discount))


@router.get("", response_model=OrderList)
def list_orders(
    q: str = "",
    status: StatusFilter = "all",
    sort: SortKey = "newest",
    page: int = Query(1, ge=1),
    per: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    q_conds = _search_conds(merchant_id, q)
    if status == "money":
        conds = q_conds + list(MONEY_CONDS)
    elif status == "putback":
        conds = q_conds + list(PUTBACK_CONDS)
    else:
        conds = q_conds + ([Order.status == status] if status != "all" else [])

    total = db.scalar(select(func.count()).select_from(Order).where(*conds)) or 0
    pages = max(1, (total + per - 1) // per)
    page = min(page, pages)

    count_map = {s: 0 for s in ORDER_STATUSES}
    for st, cnt in db.execute(
        select(Order.status, func.count()).where(*q_conds).group_by(Order.status)
    ).all():
        if st in count_map:
            count_map[st] = cnt
    counts = OrderCounts(all=sum(count_map.values()), **count_map)

    row = db.execute(
        select(
            func.count().filter(Order.status == "pending"),
            func.count().filter(Order.status == "confirmed"),
            func.count().filter(Order.status == "shipped"),
            func.count().filter(Order.status == "delivered"),
            func.coalesce(func.sum(Order.total).filter(Order.status == "delivered"), 0),
            func.count().filter(Order.status.in_(("cancelled", "returned"))),
        ).where(Order.merchant_id == merchant_id)
    ).one()
    summary = OrderSummary(
        needs_action=row[0] or 0,
        to_ship=row[1] or 0,
        in_courier=row[2] or 0,
        delivered=row[3] or 0,
        revenue=int(row[4] or 0),
        cancelled_returned=row[5] or 0,
    )

    left = func.greatest(Order.total - Order.paid_amount, 0)
    trow = db.execute(
        select(
            func.count().filter(Order.status == "pending"),
            func.count().filter(Order.status == "confirmed"),
            func.count().filter(Order.status == "shipped"),
            func.count().filter(*MONEY_CONDS),
            func.count().filter(*PUTBACK_CONDS),
            func.coalesce(func.sum(left).filter(Order.status == "delivered"), 0),
            func.coalesce(func.sum(left).filter(Order.status == "shipped"), 0),
        ).where(Order.merchant_id == merchant_id)
    ).one()
    todo = OrderTodo(
        call=trow[0] or 0,
        pack=trow[1] or 0,
        courier=trow[2] or 0,
        money=trow[3] or 0,
        putback=trow[4] or 0,
        money_due=int(trow[5] or 0),
        courier_due=int(trow[6] or 0),
    )

    items = db.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(*conds)
        .order_by(*SORT_MAP[sort])
        .offset((page - 1) * per)
        .limit(per)
    ).all()

    return OrderList(
        items=list(items), total=total, page=page, per=per, pages=pages,
        counts=counts, summary=summary, todo=todo,
    )


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _get_or_404(db, order_id, merchant_id)


@router.patch("/{order_id}/status", response_model=OrderOut)
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    if order.status != payload.status:
        apply_order_status(db, order, payload.status, payload.force)
        _add_event(order, STATUS_EVENT_LABELS[payload.status])
        db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.post("/{order_id}/restock", response_model=OrderOut)
def restock_order_items(
    order_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    restock_order(db, order)
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.post("/{order_id}/payment", response_model=OrderOut)
def record_order_payment(
    order_id: int,
    payload: OrderPaymentIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    paid = int(order.paid_amount or 0)
    left = max(0, order.total - paid)
    if payload.amount > left:
        detail = f"Only Tk {left} is still to get" if left else "This order is already paid"
        raise HTTPException(status_code=409, detail=detail)
    order.paid_amount = paid + payload.amount
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.put("/{order_id}/payment", response_model=OrderOut)
def correct_order_payment(
    order_id: int,
    payload: OrderPaidIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    """Replace the received total, to fix a wrong entry."""
    order = _lock_order(db, order_id, merchant_id)
    if payload.paid_amount > order.total:
        raise HTTPException(status_code=422, detail="Received cannot be more than the order total")
    order.paid_amount = payload.paid_amount
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.put("/{order_id}/delivery", response_model=OrderOut)
def update_order_delivery(
    order_id: int,
    payload: OrderDeliveryIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    order.customer_name = payload.customer_name
    order.customer_phone = payload.customer_phone
    order.customer_address = payload.customer_address
    order.city = payload.city
    order.delivery_fee = payload.delivery_fee
    _recalc(order)
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.patch("/{order_id}/note", response_model=OrderOut)
def update_order_note(
    order_id: int,
    payload: OrderNoteIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _get_or_404(db, order_id, merchant_id)
    note = payload.merchant_note.strip()
    if note != (order.merchant_note or ""):
        order.merchant_note = note
        db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.patch("/{order_id}/items/{item_id}", response_model=OrderOut)
def update_order_item(
    order_id: int,
    item_id: int,
    payload: OrderItemUpdateIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    item = _get_item(order, item_id)
    if payload.qty != item.qty:
        if order.restockable and item.product_id is not None and item.deducted_qty:
            raise HTTPException(status_code=409, detail="Return this item to stock first")
        sync_order_line(db, order, item, item.qty, payload.qty)
    item.price = payload.price
    item.qty = payload.qty
    _recalc(order)
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.delete("/{order_id}/items/{item_id}", response_model=OrderOut)
def delete_order_item(
    order_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    item = _get_item(order, item_id)
    if order.restockable and item.product_id is not None and item.deducted_qty:
        raise HTTPException(status_code=409, detail="Return this item to stock first")
    sync_order_line(db, order, item, item.qty, 0)
    order.items.remove(item)
    _recalc(order)
    db.commit()
    return _get_or_404(db, order_id, merchant_id)


@router.post("/{order_id}/items", response_model=OrderOut)
def add_order_item(
    order_id: int,
    payload: OrderItemAddIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    order = _lock_order(db, order_id, merchant_id)
    product = db.execute(
        select(Product).where(Product.id == payload.product_id, Product.merchant_id == merchant_id)
    ).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    image = product.img or (product.photos[0] if product.photos else "")
    item = OrderItem(
        product_id=product.id, name=product.name, variant="", image=image,
        price=product.price, qty=payload.qty,
    )
    sync_order_line(db, order, item, 0, payload.qty)
    order.items.append(item)
    _recalc(order)
    db.commit()
    return _get_or_404(db, order_id, merchant_id)
