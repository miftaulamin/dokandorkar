from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import Order, OrderItem


def mk_product(client, name="Rose Brush", stock=10, price=100):
    r = client.post("/api/products", json={"name": name, "price": price, "stock": stock})
    assert r.status_code == 201
    return r.json()["id"]


def mk_order(order_no, status="pending", items=None, minutes_ago=0, deducted=False):
    placed = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    lines = []
    for product_id, qty in items or []:
        lines.append(
            OrderItem(
                product_id=product_id,
                name=f"Item {product_id}",
                variant="",
                image="",
                price=100,
                qty=qty,
                deducted_qty=qty if deducted else 0,
            )
        )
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
            subtotal=100 * sum(q for _, q in (items or [])),
            total=100 * sum(q for _, q in (items or [])),
            created_at=placed,
            updated_at=placed,
            items=lines,
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order.id


def stock_item(client, product_id):
    items = client.get("/api/stock", params={"per": 100}).json()["items"]
    return next(i for i in items if i["id"] == product_id)


def movements(client, **params):
    return client.get("/api/stock/movements", params={"per": 50, **params}).json()["items"]


def test_hold_on_confirm_and_ship_deducts_once(client):
    pid = mk_product(client, stock=10)
    oid = mk_order("5001", items=[(pid, 3)])

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    assert r.status_code == 200
    item = stock_item(client, pid)
    assert item["stock"] == 10 and item["held"] == 3 and item["available"] == 7
    assert [m["reason"] for m in movements(client)] == ["opening"]

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "shipped"})
    assert r.status_code == 200
    body = r.json()
    assert body["items"][0]["deducted_qty"] == 3
    item = stock_item(client, pid)
    assert item["stock"] == 7 and item["held"] == 0 and item["available"] == 7
    mvs = movements(client, product_id=pid)
    assert [m["reason"] for m in mvs] == ["sale", "opening"]
    sale = mvs[0]
    assert sale["delta"] == -3 and sale["order_id"] == oid and sale["order_no"] == "5001"
    assert sale["stock_before"] == 10 and sale["stock_after"] == 7

    # shipped -> delivered changes nothing
    r = client.patch(f"/api/orders/{oid}/status", json={"status": "delivered"})
    assert r.status_code == 200 and r.json()["status"] == "delivered"
    assert stock_item(client, pid)["stock"] == 7
    assert len(movements(client, product_id=pid)) == 2

    # shipped -> confirmed puts the units back
    oid2 = mk_order("5002", items=[(pid, 2)])
    client.patch(f"/api/orders/{oid2}/status", json={"status": "confirmed"})
    client.patch(f"/api/orders/{oid2}/status", json={"status": "shipped"})
    assert stock_item(client, pid)["stock"] == 5
    r = client.patch(f"/api/orders/{oid2}/status", json={"status": "confirmed"})
    assert r.status_code == 200
    assert r.json()["items"][0]["deducted_qty"] == 0
    item = stock_item(client, pid)
    assert item["stock"] == 7 and item["held"] == 2 and item["available"] == 5
    undo = movements(client, product_id=pid)[0]
    assert undo["reason"] == "order_undo" and undo["delta"] == 2 and undo["order_no"] == "5002"


def test_confirm_to_cancelled_releases_hold(client):
    pid = mk_product(client, stock=10)
    oid = mk_order("5101", items=[(pid, 4)])
    client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    assert stock_item(client, pid)["held"] == 4
    r = client.patch(f"/api/orders/{oid}/status", json={"status": "cancelled"})
    assert r.status_code == 200
    item = stock_item(client, pid)
    assert item["stock"] == 10 and item["held"] == 0 and item["available"] == 10
    assert len(movements(client, product_id=pid)) == 1  # only opening


def test_returned_restock_once(client):
    pid = mk_product(client, stock=10)
    oid = mk_order("5201", items=[(pid, 3)])
    client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    client.patch(f"/api/orders/{oid}/status", json={"status": "shipped"})
    r = client.patch(f"/api/orders/{oid}/status", json={"status": "returned"})
    assert r.status_code == 200
    body = r.json()
    assert body["restockable"] == 3
    assert stock_item(client, pid)["stock"] == 7
    assert len(movements(client, product_id=pid)) == 2  # no automatic movement

    r = client.post(f"/api/orders/{oid}/restock")
    assert r.status_code == 200
    body = r.json()
    assert body["restockable"] == 0 and body["items"][0]["deducted_qty"] == 0
    assert stock_item(client, pid)["stock"] == 10
    ret = movements(client, product_id=pid)[0]
    assert ret["reason"] == "return" and ret["delta"] == 3 and ret["order_no"] == "5201"

    r = client.post(f"/api/orders/{oid}/restock")
    assert r.status_code == 409 and r.json()["detail"] == "Nothing to return to stock"
    assert stock_item(client, pid)["stock"] == 10
    assert len(movements(client, product_id=pid)) == 3


def test_shortage_409_changes_nothing(client):
    pid = mk_product(client, stock=2)
    oid = mk_order("5301", items=[(pid, 5)])

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Rose Brush (need 5, 2 available)"
    body = client.get(f"/api/orders/{oid}").json()
    assert body["status"] == "pending" and body["events"] == []
    assert stock_item(client, pid)["stock"] == 2 and stock_item(client, pid)["held"] == 0
    assert len(movements(client, product_id=pid)) == 1

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed", "force": True})
    assert r.status_code == 200
    item = stock_item(client, pid)
    assert item["held"] == 5 and item["available"] == -3

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "shipped"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Rose Brush (need 5, 2 available)"
    assert stock_item(client, pid)["stock"] == 2

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "shipped", "force": True})
    assert r.status_code == 200
    body = r.json()
    assert body["items"][0]["deducted_qty"] == 2
    assert stock_item(client, pid)["stock"] == 0

    client.patch(f"/api/orders/{oid}/status", json={"status": "returned"})
    assert client.get(f"/api/orders/{oid}").json()["restockable"] == 2
    client.post(f"/api/orders/{oid}/restock")
    assert stock_item(client, pid)["stock"] == 2


def test_two_lines_same_product_summed_and_force_partial(client):
    pid = mk_product(client, stock=4)
    oid = mk_order("5401", items=[(pid, 3), (pid, 3)])

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Rose Brush (need 6, 4 available)"

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "shipped", "force": True})
    assert r.status_code == 200
    assert [i["deducted_qty"] for i in r.json()["items"]] == [3, 1]
    assert stock_item(client, pid)["stock"] == 0

    client.patch(f"/api/orders/{oid}/status", json={"status": "returned"})
    assert client.get(f"/api/orders/{oid}").json()["restockable"] == 4
    client.post(f"/api/orders/{oid}/restock")
    assert stock_item(client, pid)["stock"] == 4


def test_own_hold_not_counted_against_itself(client):
    pid = mk_product(client, stock=5)
    oid = mk_order("5501", items=[(pid, 5)])
    assert client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"}).status_code == 200
    assert stock_item(client, pid)["available"] == 0
    r = client.patch(f"/api/orders/{oid}/status", json={"status": "shipped"})
    assert r.status_code == 200
    assert stock_item(client, pid)["stock"] == 0

    pid2 = mk_product(client, "Comb", stock=5)
    o2 = mk_order("5502", items=[(pid2, 3)])
    assert client.patch(f"/api/orders/{o2}/status", json={"status": "confirmed"}).status_code == 200
    o3 = mk_order("5503", items=[(pid2, 3)])
    r = client.patch(f"/api/orders/{o3}/status", json={"status": "confirmed"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Comb (need 3, 2 available)"

    o4 = mk_order("5504", items=[(pid2, 2)])
    assert client.patch(f"/api/orders/{o4}/status", json={"status": "shipped"}).status_code == 200
    assert stock_item(client, pid2)["stock"] == 3
    o5 = mk_order("5505", items=[(pid2, 1)])
    r = client.patch(f"/api/orders/{o5}/status", json={"status": "shipped"})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Comb (need 1, 0 available)"


def test_line_edits_on_shipped_order(client):
    pid = mk_product(client, stock=10)
    oid = mk_order("5601", items=[(pid, 2)])
    client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    client.patch(f"/api/orders/{oid}/status", json={"status": "shipped"})
    item_id = client.get(f"/api/orders/{oid}").json()["items"][0]["id"]
    assert stock_item(client, pid)["stock"] == 8

    r = client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 100, "qty": 5})
    assert r.status_code == 200
    assert r.json()["items"][0]["deducted_qty"] == 5
    assert stock_item(client, pid)["stock"] == 5
    mv = movements(client, product_id=pid)[0]
    assert mv["reason"] == "sale" and mv["delta"] == -3 and mv["order_no"] == "5601"

    r = client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 100, "qty": 3})
    assert r.status_code == 200
    assert r.json()["items"][0]["deducted_qty"] == 3
    assert stock_item(client, pid)["stock"] == 7
    mv = movements(client, product_id=pid)[0]
    assert mv["reason"] == "order_undo" and mv["delta"] == 2

    before = len(movements(client, product_id=pid))
    r = client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 150, "qty": 3})
    assert r.status_code == 200
    assert stock_item(client, pid)["stock"] == 7
    assert len(movements(client, product_id=pid)) == before

    r = client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 100, "qty": 12})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Rose Brush (need 9, 7 available)"
    assert stock_item(client, pid)["stock"] == 7

    r = client.delete(f"/api/orders/{oid}/items/{item_id}")
    assert r.status_code == 200 and r.json()["items"] == []
    assert stock_item(client, pid)["stock"] == 10

    oid2 = mk_order("5602", items=[(pid, 1)])
    client.patch(f"/api/orders/{oid2}/status", json={"status": "shipped"})
    assert stock_item(client, pid)["stock"] == 9
    r = client.post(f"/api/orders/{oid2}/items", json={"product_id": pid, "qty": 4})
    assert r.status_code == 200
    assert r.json()["items"][-1]["deducted_qty"] == 4
    assert stock_item(client, pid)["stock"] == 5

    r = client.post(f"/api/orders/{oid2}/items", json={"product_id": pid, "qty": 9})
    assert r.status_code == 409
    assert r.json()["detail"] == "Not enough stock: Rose Brush (need 9, 5 available)"
    assert len(client.get(f"/api/orders/{oid2}").json()["items"]) == 2
    assert stock_item(client, pid)["stock"] == 5

    # Editing lines of a pending order never changes stock
    oid3 = mk_order("5603", items=[(pid, 1)])
    i3 = client.get(f"/api/orders/{oid3}").json()["items"][0]["id"]
    client.patch(f"/api/orders/{oid3}/items/{i3}", json={"price": 100, "qty": 8})
    assert stock_item(client, pid)["stock"] == 5
    assert client.get(f"/api/orders/{oid3}").json()["items"][0]["deducted_qty"] == 0


def test_lines_without_product_ignored(client):
    pid = mk_product(client, stock=5)
    oid = mk_order("5701", status="shipped", items=[(None, 3)])
    r = client.patch(f"/api/orders/{oid}/status", json={"status": "delivered"})
    assert r.status_code == 200
    assert stock_item(client, pid)["stock"] == 5
    item_id = client.get(f"/api/orders/{oid}").json()["items"][0]["id"]
    assert client.patch(
        f"/api/orders/{oid}/items/{item_id}", json={"price": 100, "qty": 5}
    ).status_code == 200
    assert client.delete(f"/api/orders/{oid}/items/{item_id}").status_code == 200
    assert len(movements(client, product_id=pid)) == 1

    pid2 = mk_product(client, "Comb", stock=5)
    oid2 = mk_order("5702", items=[(pid2, 2)])
    client.patch(f"/api/orders/{oid2}/status", json={"status": "shipped"})
    assert stock_item(client, pid2)["stock"] == 3
    assert client.delete(f"/api/products/{pid2}").status_code == 204
    o = client.get(f"/api/orders/{oid2}").json()
    assert o["items"][0]["product_id"] is None
    r = client.patch(f"/api/orders/{oid2}/status", json={"status": "returned"})
    assert r.json()["restockable"] == 0
    assert client.post(f"/api/orders/{oid2}/restock").status_code == 409
    assert stock_item(client, pid)["stock"] == 5


def test_stock_adjust_add_remove_set(client):
    pid = mk_product(client, stock=5)

    r = client.post(
        f"/api/stock/{pid}/adjust",
        json={"mode": "add", "qty": 3, "reason": "restock", "note": "New lot"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["product"]["stock"] == 8 and body["product"]["available"] == 8
    assert body["product"]["held"] == 0 and body["product"]["sold_30d"] == 0
    mv = body["movement"]
    assert mv["delta"] == 3 and mv["stock_before"] == 5 and mv["stock_after"] == 8
    assert mv["reason"] == "restock" and mv["note"] == "New lot" and mv["order_no"] is None

    r = client.post(f"/api/stock/{pid}/adjust", json={"mode": "remove", "qty": 10, "reason": "damaged"})
    assert r.status_code == 409 and r.json()["detail"] == "Only 8 on hand"
    assert stock_item(client, pid)["stock"] == 8

    r = client.post(f"/api/stock/{pid}/adjust", json={"mode": "remove", "qty": 2, "reason": "damaged"})
    assert r.status_code == 200 and r.json()["product"]["stock"] == 6
    assert r.json()["movement"]["delta"] == -2 and r.json()["movement"]["reason"] == "damaged"

    r = client.post(f"/api/stock/{pid}/adjust", json={"mode": "set", "qty": 6, "reason": "correction"})
    assert r.status_code == 200 and r.json()["movement"] is None

    r = client.post(f"/api/stock/{pid}/adjust", json={"mode": "set", "qty": 0, "reason": "correction"})
    assert r.status_code == 200 and r.json()["product"]["stock"] == 0
    assert r.json()["movement"]["delta"] == -6

    assert client.post(f"/api/stock/{pid}/adjust", json={"mode": "add", "qty": 0, "reason": "restock"}).status_code == 422
    assert client.post(f"/api/stock/{pid}/adjust", json={"mode": "remove", "qty": 0, "reason": "restock"}).status_code == 422
    assert client.post(f"/api/stock/{pid}/adjust", json={"mode": "set", "qty": 10000001, "reason": "correction"}).status_code == 422
    assert client.post(f"/api/stock/{pid}/adjust", json={"mode": "add", "qty": 1, "reason": "sale"}).status_code == 422
    client.post(f"/api/stock/{pid}/adjust", json={"mode": "set", "qty": 1, "reason": "correction"})
    r = client.post(f"/api/stock/{pid}/adjust", json={"mode": "add", "qty": 10000000, "reason": "restock"})
    assert r.status_code == 422
    assert stock_item(client, pid)["stock"] == 1


def test_low_stock_at_changes_status_and_counts(client):
    pid = mk_product(client, stock=5)
    assert client.get(f"/api/products/{pid}").json()["low_stock_at"] == 3
    assert stock_item(client, pid)["available"] == 5
    assert client.get("/api/stock", params={"status": "in"}).json()["total"] == 1

    r = client.patch(f"/api/stock/{pid}/settings", json={"low_stock_at": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["low_stock_at"] == 5 and body["available"] == 5 and body["stock"] == 5
    listing = client.get("/api/stock", params={"status": "low"}).json()
    assert listing["total"] == 1 and listing["counts"] == {"all": 1, "in_stock": 0, "low": 1, "out": 0}
    assert listing["summary"]["low"] == 1

    r = client.patch(f"/api/stock/{pid}/settings", json={"low_stock_at": 0})
    assert r.status_code == 200
    assert client.get("/api/stock", params={"status": "in"}).json()["total"] == 1
    assert client.patch(f"/api/stock/{pid}/settings", json={"low_stock_at": -1}).status_code == 422
    assert client.patch(f"/api/stock/{pid}/settings", json={"low_stock_at": 100001}).status_code == 422
    assert client.patch("/api/stock/999999/settings", json={"low_stock_at": 2}).status_code == 404


def test_tabs_and_sorting_use_available(client):
    p1 = mk_product(client, "Held Out", stock=5, price=100)
    p2 = mk_product(client, "Held Low", stock=2, price=200)
    p3 = mk_product(client, "Plenty", stock=10, price=300)
    o1 = mk_order("5801", items=[(p1, 5)])
    o2 = mk_order("5802", items=[(p2, 1)])
    client.patch(f"/api/orders/{o1}/status", json={"status": "confirmed"})
    client.patch(f"/api/orders/{o2}/status", json={"status": "confirmed"})

    body = client.get("/api/stock").json()
    assert body["counts"] == {"all": 3, "in_stock": 1, "low": 1, "out": 1}
    summary = body["summary"]
    assert summary == {
        "products": 3, "units": 17, "held": 6, "low": 1, "out": 1,
        "value": 5 * 100 + 2 * 200 + 10 * 300,
    }
    assert [i["name"] for i in body["items"]] == ["Held Out", "Held Low", "Plenty"]
    assert body["items"][0]["available"] == 0 and body["items"][1]["available"] == 1

    assert [i["id"] for i in client.get("/api/stock", params={"status": "out"}).json()["items"]] == [p1]
    assert [i["id"] for i in client.get("/api/stock", params={"status": "low"}).json()["items"]] == [p2]
    assert [i["id"] for i in client.get("/api/stock", params={"status": "in"}).json()["items"]] == [p3]
    asc = client.get("/api/stock", params={"sort": "stock_asc"}).json()["items"]
    assert [i["available"] for i in asc] == [0, 1, 10]
    desc = client.get("/api/stock", params={"sort": "stock_desc"}).json()["items"]
    assert [i["available"] for i in desc] == [10, 1, 0]
    priority = client.get("/api/stock", params={"sort": "priority"}).json()["items"]
    assert [i["available"] for i in priority] == [0, 1, 10]


def test_sold_30d_ignores_old_and_cancelled(client):
    pid = mk_product(client, stock=10)
    mk_order("5901", status="shipped", items=[(pid, 2)], minutes_ago=40 * 24 * 60, deducted=True)
    mk_order("5902", status="shipped", items=[(pid, 3)], minutes_ago=5 * 24 * 60, deducted=True)
    mk_order("5903", status="cancelled", items=[(pid, 4)], minutes_ago=60, deducted=True)
    mk_order("5904", status="delivered", items=[(pid, 1)], minutes_ago=60, deducted=True)
    assert stock_item(client, pid)["sold_30d"] == 4


def test_movements_reason_filter(client):
    pid = mk_product(client, stock=5)
    client.post(f"/api/stock/{pid}/adjust", json={"mode": "add", "qty": 2, "reason": "restock"})
    client.post(f"/api/stock/{pid}/adjust", json={"mode": "remove", "qty": 1, "reason": "damaged"})
    client.post(f"/api/stock/{pid}/adjust", json={"mode": "set", "qty": 9, "reason": "correction"})

    all_mv = movements(client, product_id=pid)
    assert [m["reason"] for m in all_mv] == ["correction", "damaged", "restock", "opening"]
    assert [m["reason"] for m in movements(client, product_id=pid, reason="damaged")] == ["damaged"]
    assert movements(client, product_id=pid, reason="sale") == []
    assert all(m["order_id"] is None and m["order_no"] is None for m in all_mv)


def test_product_put_stock_and_opening_movement(client):
    r = client.post("/api/products", json={"name": "Brush", "price": 100, "stock": 7})
    pid = r.json()["id"]
    mvs = movements(client, product_id=pid)
    assert len(mvs) == 1
    opening = mvs[0]
    assert opening["reason"] == "opening" and opening["delta"] == 7
    assert opening["stock_before"] == 0 and opening["stock_after"] == 7

    base = {"name": "Brush", "price": 100, "category": "", "status": "draft"}
    r = client.put(f"/api/products/{pid}", json=base)
    assert r.status_code == 200 and r.json()["stock"] == 7
    assert len(movements(client, product_id=pid)) == 1

    r = client.put(f"/api/products/{pid}", json={**base, "stock": None})
    assert r.status_code == 200 and r.json()["stock"] == 7

    r = client.put(f"/api/products/{pid}", json={**base, "stock": 7})
    assert r.status_code == 200 and r.json()["stock"] == 7
    assert len(movements(client, product_id=pid)) == 1

    r = client.put(f"/api/products/{pid}", json={**base, "stock": 9})
    assert r.status_code == 200 and r.json()["stock"] == 9
    mvs = movements(client, product_id=pid)
    assert len(mvs) == 2
    mv = mvs[0]
    assert mv["reason"] == "correction" and mv["delta"] == 2
    assert mv["note"] == "Edited on product page"
    assert mv["stock_before"] == 7 and mv["stock_after"] == 9

    pid0 = client.post("/api/products", json={"name": "Zero", "price": 50, "stock": 0}).json()["id"]
    assert movements(client, product_id=pid0) == []


def test_concurrent_remove_never_loses_updates(client):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from app.main import app

    pid = mk_product(client, stock=40)
    barrier = threading.Barrier(2)

    def worker():
        with TestClient(app) as c:
            barrier.wait()
            for _ in range(20):
                r = c.post(
                    f"/api/stock/{pid}/adjust",
                    json={"mode": "remove", "qty": 1, "reason": "sold_elsewhere"},
                )
                assert r.status_code == 200, r.text

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        for f in futures:
            f.result()

    item = stock_item(client, pid)
    assert item["stock"] == 0
    assert len(movements(client, product_id=pid, reason="sold_elsewhere")) == 40
    assert len(movements(client, product_id=pid)) == 41


def set_status(client, order_id, status, **extra):
    return client.patch(f"/api/orders/{order_id}/status", json={"status": status, **extra})


def test_undoing_a_shipment_counts_the_orders_own_units(client):
    pid = mk_product(client, stock=2)
    oid = mk_order("6001", items=[(pid, 2)])
    set_status(client, oid, "confirmed")
    set_status(client, oid, "shipped")
    assert stock_item(client, pid)["stock"] == 0
    assert set_status(client, oid, "confirmed").status_code == 200
    item = stock_item(client, pid)
    assert item["stock"] == 2 and item["held"] == 2

    # same after a return that was not put back on the shelf yet
    set_status(client, oid, "shipped")
    set_status(client, oid, "returned")
    assert set_status(client, oid, "confirmed").status_code == 200
    assert stock_item(client, pid)["stock"] == 2


def test_lowering_a_partly_filled_line_never_takes_stock(client):
    pid = mk_product(client, stock=1)
    oid = mk_order("6101", items=[(pid, 5)])
    set_status(client, oid, "shipped", force=True)
    line = client.get(f"/api/orders/{oid}").json()["items"][0]
    assert line["deducted_qty"] == 1
    client.post(f"/api/stock/{pid}/adjust", json={"mode": "add", "qty": 10, "reason": "restock"})

    url = f"/api/orders/{oid}/items/{line['id']}"
    r = client.patch(url, json={"price": 100, "qty": 3})
    assert r.status_code == 200 and r.json()["items"][0]["deducted_qty"] == 1
    assert stock_item(client, pid)["stock"] == 10

    # raising takes only the extra units
    r = client.patch(url, json={"price": 100, "qty": 4})
    assert r.json()["items"][0]["deducted_qty"] == 2
    assert stock_item(client, pid)["stock"] == 9


def test_returned_line_cannot_be_removed_before_restock(client):
    pid = mk_product(client, stock=5)
    oid = mk_order("6201", items=[(pid, 2)])
    set_status(client, oid, "shipped")
    set_status(client, oid, "returned")
    url = f"/api/orders/{oid}/items/{client.get(f'/api/orders/{oid}').json()['items'][0]['id']}"
    r = client.delete(url)
    assert r.status_code == 409 and r.json()["detail"] == "Return this item to stock first"
    client.post(f"/api/orders/{oid}/restock")
    assert client.delete(url).status_code == 200
    assert stock_item(client, pid)["stock"] == 5


def test_two_orders_cannot_both_confirm_the_last_piece(client):
    from concurrent.futures import ThreadPoolExecutor

    pid = mk_product(client, stock=1)
    orders = [mk_order(str(6300 + i), items=[(pid, 1)]) for i in range(6)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(lambda oid: set_status(client, oid, "confirmed").status_code, orders))
    assert sorted(codes) == [200] + [409] * 5
    assert stock_item(client, pid)["available"] == 0


def test_unknown_movement_reason_is_rejected(client):
    assert client.get("/api/stock/movements", params={"reason": "bogus"}).status_code == 422


def line_url(client, oid):
    return f"/api/orders/{oid}/items/{client.get(f'/api/orders/{oid}').json()['items'][0]['id']}"


def test_confirmed_order_cannot_grow_into_stock_held_for_others(client):
    pid = mk_product(client, stock=5)
    a, b = mk_order("6401", items=[(pid, 3)]), mk_order("6402", items=[(pid, 1)])
    assert set_status(client, a, "confirmed").status_code == 200
    assert set_status(client, b, "confirmed").status_code == 200
    url = line_url(client, a)
    r = client.patch(url, json={"price": 100, "qty": 5})
    assert r.status_code == 409 and "need 5, 4 available" in r.json()["detail"]
    assert client.patch(url, json={"price": 100, "qty": 4}).status_code == 200
    assert client.post(f"/api/orders/{a}/items", json={"product_id": pid, "qty": 1}).status_code == 409
    assert client.patch(url, json={"price": 100, "qty": 1}).status_code == 200
    assert client.post(f"/api/orders/{a}/items", json={"product_id": pid, "qty": 3}).status_code == 200


def test_returned_line_qty_is_locked_until_restocked(client):
    pid = mk_product(client, stock=5)
    oid = mk_order("6501", items=[(pid, 3)])
    set_status(client, oid, "shipped")
    set_status(client, oid, "returned")
    url = line_url(client, oid)
    assert client.patch(url, json={"price": 90, "qty": 1}).status_code == 409
    assert client.patch(url, json={"price": 90, "qty": 3}).status_code == 200
    client.post(f"/api/orders/{oid}/restock")
    assert client.patch(url, json={"price": 90, "qty": 1}).status_code == 200
    assert stock_item(client, pid)["stock"] == 5
