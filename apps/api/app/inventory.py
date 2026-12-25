from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .models import Order, OrderItem, Product, StockMovement

OUT_STATUSES = ("shipped", "delivered")


def held_subquery(merchant_id: int):
    return (
        select(
            OrderItem.product_id.label("product_id"),
            func.sum(OrderItem.qty).label("qty"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.merchant_id == merchant_id,
            Order.status == "confirmed",
            OrderItem.product_id.is_not(None),
        )
        .group_by(OrderItem.product_id)
        .subquery()
    )


def sold_subquery(merchant_id: int):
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
            Order.created_at >= func.now() - text("interval '30 days'"),
        )
        .group_by(OrderItem.product_id)
        .subquery()
    )


def lock_products(db: Session, merchant_id: int, ids) -> dict[int, Product]:
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    rows = db.scalars(
        select(Product)
        .where(Product.merchant_id == merchant_id, Product.id.in_(ids))
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {p.id: p for p in rows}


def change_stock(db: Session, product: Product, delta: int, reason: str, note: str = "", order=None):
    if delta == 0:
        return None
    before = int(product.stock or 0)
    after = before + delta
    product.stock = after
    movement = StockMovement(
        merchant_id=product.merchant_id,
        product_id=product.id,
        product_name=product.name,
        delta=delta,
        stock_before=before,
        stock_after=after,
        reason=reason,
        note=note,
        order_id=order.id if order is not None else None,
    )
    db.add(movement)
    return movement


def _other_held(db: Session, merchant_id: int, order_id: int, product_ids) -> dict[int, int]:
    if not product_ids:
        return {}
    rows = db.execute(
        select(OrderItem.product_id, func.sum(OrderItem.qty))
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.merchant_id == merchant_id,
            Order.status == "confirmed",
            Order.id != order_id,
            OrderItem.product_id.in_(list(product_ids)),
        )
        .group_by(OrderItem.product_id)
    ).all()
    return {pid: int(qty or 0) for pid, qty in rows}


def _line_totals(order: Order) -> dict[int, dict]:
    totals: dict[int, dict] = {}
    for item in order.items:
        if item.product_id is None:
            continue
        row = totals.setdefault(item.product_id, {"qty": 0, "deducted": 0})
        row["qty"] += int(item.qty or 0)
        row["deducted"] += int(item.deducted_qty or 0)
    return totals


def _shortage(problems: list[tuple[str, int, int]]) -> str:
    parts = [f"{name} (need {need}, {available} available)" for name, need, available in problems]
    return "Not enough stock: " + "; ".join(parts)


def apply_order_status(db: Session, order: Order, new_status: str, force: bool = False) -> None:
    old = order.status
    if old == new_status:
        return
    merchant_id = order.merchant_id
    totals = _line_totals(order)
    ids = sorted(totals)
    products = lock_products(db, merchant_id, ids)
    old_out = old in OUT_STATUSES
    new_out = new_status in OUT_STATUSES

    if old_out and new_out:
        order.status = new_status
        return

    if new_status in ("pending", "confirmed"):
        if new_status == "confirmed" and not force:
            other = _other_held(db, merchant_id, order.id, ids)
            problems = []
            for pid in ids:
                product = products.get(pid)
                if product is None:
                    continue
                needed = totals[pid]["qty"]
                # Units this order took out come back below, so they count as available to it.
                on_hand = int(product.stock or 0) + totals[pid]["deducted"]
                available = on_hand - other.get(pid, 0)
                if needed > 0 and needed > available:
                    problems.append((product.name, needed, available))
            if problems:
                raise HTTPException(status_code=409, detail=_shortage(problems))
        # Units this order already took out go back when it is not shipped/delivered.
        for item in order.items:
            qty = int(item.deducted_qty or 0)
            if qty <= 0 or item.product_id is None:
                continue
            product = products.get(item.product_id)
            if product is None:
                continue
            change_stock(db, product, qty, "order_undo", order=order)
            item.deducted_qty = 0
        order.status = new_status
        return

    if new_out:
        # A confirmed order already owns its hold, so only its own quantities matter.
        other = {} if old == "confirmed" else _other_held(db, merchant_id, order.id, ids)
        if not force:
            problems = []
            for pid in ids:
                product = products.get(pid)
                if product is None:
                    continue
                needed = totals[pid]["qty"] - totals[pid]["deducted"]
                available = int(product.stock or 0) - other.get(pid, 0)
                if needed > 0 and needed > available:
                    problems.append((product.name, needed, available))
            if problems:
                raise HTTPException(status_code=409, detail=_shortage(problems))

        for item in order.items:
            if item.product_id is None:
                continue
            product = products.get(item.product_id)
            if product is None:
                continue
            need = int(item.qty or 0) - int(item.deducted_qty or 0)
            if need <= 0:
                continue
            take = min(need, int(product.stock or 0)) if force else need
            if take <= 0:
                continue
            change_stock(db, product, -take, "sale", order=order)
            item.deducted_qty = int(item.deducted_qty or 0) + take
        order.status = new_status
        return

    order.status = new_status


def sync_order_line(db: Session, order: Order, item: OrderItem, old_qty: int, new_qty: int) -> None:
    """Follow a line edit: a confirmed order may only hold more if it is free,
    a shipped/delivered order takes the extra units or returns them."""
    if order.status == "confirmed" and item.product_id is not None and new_qty > old_qty:
        product = lock_products(db, order.merchant_id, [item.product_id]).get(item.product_id)
        if product is not None:
            held = _line_totals(order).get(item.product_id, {"qty": 0})["qty"]
            other = _other_held(db, order.merchant_id, order.id, [item.product_id])
            need = held + new_qty - old_qty
            free = int(product.stock or 0) - other.get(item.product_id, 0)
            if need > free:
                raise HTTPException(status_code=409, detail=_shortage([(product.name, need, free)]))
        return
    if order.status not in OUT_STATUSES or item.product_id is None:
        return
    current = int(item.deducted_qty or 0)
    # A line shipped with too little stock has taken fewer units than its qty.
    target = current + new_qty - old_qty if new_qty > old_qty else min(current, new_qty)
    if target == current:
        return
    products = lock_products(db, order.merchant_id, [item.product_id])
    product = products.get(item.product_id)
    if product is None:
        return
    if target > current:
        need = target - current
        on_hand = int(product.stock or 0)
        if need > on_hand:
            raise HTTPException(
                status_code=409,
                detail=f"Not enough stock: {product.name} (need {need}, {on_hand} available)",
            )
        change_stock(db, product, -need, "sale", order=order)
    else:
        change_stock(db, product, current - target, "order_undo", order=order)
    item.deducted_qty = target


def restock_order(db: Session, order: Order) -> None:
    if order.status not in ("returned", "cancelled"):
        raise HTTPException(status_code=409, detail="Nothing to return to stock")
    if order.restockable == 0:
        raise HTTPException(status_code=409, detail="Nothing to return to stock")
    ids = [
        i.product_id
        for i in order.items
        if i.product_id is not None and int(i.deducted_qty or 0) > 0
    ]
    products = lock_products(db, order.merchant_id, ids)
    for item in order.items:
        qty = int(item.deducted_qty or 0)
        if qty > 0 and item.product_id is not None:
            product = products.get(item.product_id)
            if product is not None:
                change_stock(db, product, qty, "return", order=order)
        item.deducted_qty = 0
