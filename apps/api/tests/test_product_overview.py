from datetime import datetime, time, timedelta, timezone

from app.db import SessionLocal
from app.models import Order, OrderItem

DHAKA = timezone(timedelta(hours=6))


def mk_product(client, name="Rose Brush", stock=10, price=100):
    r = client.post("/api/products", json={"name": name, "price": price, "stock": stock})
    assert r.status_code == 201
    return r.json()["id"]


def mk_order(order_no, status="pending", lines=None, created_at=None):
    placed = created_at or datetime.now(timezone.utc)
    items = [
        OrderItem(
            product_id=product_id,
            name=f"Item {product_id}",
            variant="",
            image="",
            price=price,
            qty=qty,
            deducted_qty=0,
        )
        for product_id, qty, price in (lines or [])
    ]
    with SessionLocal() as db:
        order = Order(
            merchant_id=1,
            order_no=str(order_no),
            customer_name="Test Customer",
            customer_phone="01700000000",
            customer_address="House 1",
            city="Dhaka",
            status=status,
            payment_method="cod",
            subtotal=sum(price * qty for _, qty, price in (lines or [])),
            total=sum(price * qty for _, qty, price in (lines or [])),
            created_at=placed,
            updated_at=placed,
            items=items,
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order.id


def overview(client, product_id):
    return client.get(f"/api/products/{product_id}/overview")


def dhaka_today():
    return datetime.now(DHAKA).date()


def on_day(d):
    return datetime.combine(d, time(12), tzinfo=DHAKA)


def test_missing_product_404(client):
    assert overview(client, 9999).status_code == 404


def test_untouched_product_zeros_and_30_days(client):
    pid = mk_product(client)
    r = overview(client, pid)
    assert r.status_code == 200
    body = r.json()
    assert body["product"]["id"] == pid
    assert body["pieces"] == {
        "waiting": 0,
        "pack": 0,
        "courier": 0,
        "delivered": 0,
        "came_back": 0,
    }
    assert body["earned"] == 0
    assert body["orders"] == []
    assert body["orders_total"] == 0
    assert len(body["days"]) == 30
    assert all(d["qty"] == 0 for d in body["days"])
    assert body["days"][-1]["date"] == dhaka_today().isoformat()


def test_pieces_earned_and_all_six_statuses(client):
    pid = mk_product(client)
    mk_order("1", "pending", [(pid, 2, 100)])
    mk_order("2", "confirmed", [(pid, 3, 100)])
    mk_order("3", "shipped", [(pid, 4, 100)])
    mk_order("4", "delivered", [(pid, 5, 120)])
    mk_order("5", "cancelled", [(pid, 6, 100)])
    mk_order("6", "returned", [(pid, 7, 100)])
    body = overview(client, pid).json()
    assert body["pieces"] == {
        "waiting": 2,
        "pack": 3,
        "courier": 4,
        "delivered": 5,
        "came_back": 7,
    }
    assert body["earned"] == 5 * 120
    assert body["orders_total"] == 6
    assert len(body["orders"]) == 6


def test_two_lines_same_product_one_row_summed(client):
    pid = mk_product(client)
    oid = mk_order("10", "pending", [(pid, 2, 100), (pid, 3, 150)])
    body = overview(client, pid).json()
    assert body["orders_total"] == 1
    assert len(body["orders"]) == 1
    row = body["orders"][0]
    assert row["id"] == oid
    assert row["qty"] == 5
    assert row["amount"] == 2 * 100 + 3 * 150


def test_only_six_newest_orders(client):
    pid = mk_product(client)
    base = datetime.now(timezone.utc) - timedelta(hours=1)
    ids = []
    for i in range(8):
        ids.append(
            mk_order(str(100 + i), "pending", [(pid, 1, 100)], created_at=base + timedelta(minutes=i))
        )
    body = overview(client, pid).json()
    assert body["orders_total"] == 8
    assert len(body["orders"]) == 6
    got = [o["id"] for o in body["orders"]]
    assert got == list(reversed(ids))[:6]


def test_days_dhaka_window_and_shipped_delivered_only(client):
    pid = mk_product(client)
    today = dhaka_today()
    d3 = today - timedelta(days=3)
    d10 = today - timedelta(days=10)
    old = today - timedelta(days=30)
    mk_order("201", "shipped", [(pid, 2, 100)], created_at=on_day(today))
    mk_order("202", "delivered", [(pid, 3, 100)], created_at=on_day(d3))
    mk_order("203", "shipped", [(pid, 4, 100)], created_at=on_day(d10))
    mk_order("204", "pending", [(pid, 5, 100)], created_at=on_day(d3))
    mk_order("205", "confirmed", [(pid, 6, 100)], created_at=on_day(d3))
    mk_order("206", "cancelled", [(pid, 7, 100)], created_at=on_day(d3))
    mk_order("207", "returned", [(pid, 8, 100)], created_at=on_day(d3))
    mk_order("208", "delivered", [(pid, 9, 100)], created_at=on_day(old))
    body = overview(client, pid).json()
    days = body["days"]
    assert len(days) == 30
    assert days[-1]["date"] == today.isoformat()
    assert days[0]["date"] == (today - timedelta(days=29)).isoformat()
    by_date = {d["date"]: d["qty"] for d in days}
    assert by_date[today.isoformat()] == 2
    assert by_date[d3.isoformat()] == 3
    assert by_date[d10.isoformat()] == 4
    assert old.isoformat() not in by_date
    assert sum(d["qty"] for d in days) == 2 + 3 + 4


def test_other_product_lines_not_counted(client):
    pid = mk_product(client, name="Rose Brush")
    other = mk_product(client, name="Lotus Comb")
    oid = mk_order("301", "delivered", [(pid, 2, 100), (other, 9, 100)], created_at=on_day(dhaka_today()))
    body = overview(client, pid).json()
    assert body["orders_total"] == 1
    assert body["pieces"]["delivered"] == 2
    assert body["earned"] == 2 * 100
    assert body["days"][-1]["qty"] == 2
    assert body["orders"][0]["id"] == oid
    assert body["orders"][0]["qty"] == 2
    assert body["orders"][0]["amount"] == 200
