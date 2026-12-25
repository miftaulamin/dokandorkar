from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import Order, OrderItem


def make_order(
    order_no,
    status="pending",
    total=500,
    name="Nusrat Jahan",
    phone="01700000000",
    city="Dhaka",
    minutes_ago=0,
    items=None,
    paid_amount=0,
):
    placed = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    with SessionLocal() as db:
        order = Order(
            merchant_id=1,
            order_no=str(order_no),
            customer_name=name,
            customer_phone=phone,
            customer_address="House 12, Road 5, Dhanmondi",
            city=city,
            note="Please call before delivery" if status == "pending" else "",
            status=status,
            payment_method="cod",
            subtotal=total,
            delivery_fee=0,
            discount=0,
            total=total,
            paid_amount=paid_amount,
            created_at=placed,
            updated_at=placed,
            items=items
            or [OrderItem(product_id=None, name="Rose Sandalwood Hair Brush", variant="", image="", price=total, qty=1)],
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order.id


def test_orders_list_counts_and_summary(client):
    make_order("1001", status="pending", total=500, minutes_ago=50)
    make_order("1002", status="confirmed", total=100, minutes_ago=40)
    make_order("1003", status="delivered", total=200, minutes_ago=30)
    make_order("1004", status="delivered", total=300, minutes_ago=20)
    make_order("1005", status="cancelled", total=400, minutes_ago=10)

    r = client.get("/api/orders")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 5
    assert [i["order_no"] for i in body["items"]] == ["1005", "1004", "1003", "1002", "1001"]
    assert body["counts"] == {
        "all": 5, "pending": 1, "confirmed": 1, "shipped": 0,
        "delivered": 2, "cancelled": 1, "returned": 0,
    }
    summary = body["summary"]
    assert summary["needs_action"] == 1
    assert summary["to_ship"] == 1
    assert summary["in_courier"] == 0
    assert summary["delivered"] == 2
    assert summary["revenue"] == 500
    assert summary["cancelled_returned"] == 1


def test_orders_filters_search_and_sort(client):
    make_order("1001", status="pending", total=500, name="Nusrat Jahan", phone="01711111111", minutes_ago=50)
    make_order("1002", status="delivered", total=1500, name="Tanvir Ahmed", phone="01822222222", minutes_ago=40)
    make_order("1003", status="pending", total=900, name="Sadia Islam", phone="01933333333", minutes_ago=30)

    pending = client.get("/api/orders", params={"status": "pending"}).json()
    assert pending["total"] == 2
    assert all(i["status"] == "pending" for i in pending["items"])
    assert pending["counts"]["all"] == 3  # tab counts ignore the active tab, respect the search

    assert client.get("/api/orders", params={"q": "Nusrat"}).json()["total"] == 1
    assert client.get("/api/orders", params={"q": "01822222222"}).json()["total"] == 1
    assert client.get("/api/orders", params={"q": "1003"}).json()["items"][0]["customer_name"] == "Sadia Islam"

    none = client.get("/api/orders", params={"q": "zzzzzz"}).json()
    assert none["total"] == 0
    assert none["counts"]["all"] == 0
    assert none["summary"]["needs_action"] == 2  # summary cards stay global

    desc = client.get("/api/orders", params={"sort": "total_desc"}).json()
    assert [i["total"] for i in desc["items"]] == [1500, 900, 500]
    asc = client.get("/api/orders", params={"sort": "total_asc"}).json()
    assert [i["total"] for i in asc["items"]] == [500, 900, 1500]
    oldest = client.get("/api/orders", params={"sort": "oldest"}).json()
    assert [i["order_no"] for i in oldest["items"]] == ["1001", "1002", "1003"]


def test_order_detail_and_status_update(client):
    oid = make_order(
        "2001",
        status="pending",
        total=1600,
        items=[
            OrderItem(product_id=None, name="Shampoo", variant="", image="", price=1350, qty=1),
            OrderItem(product_id=None, name="Small Brush", variant="", image="", price=250, qty=1),
        ],
    )

    detail = client.get(f"/api/orders/{oid}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["order_no"] == "2001"
    assert len(body["items"]) == 2
    assert body["items"][0]["name"] == "Shampoo"
    assert body["total"] == 1600

    for status in ("confirmed", "shipped", "delivered"):
        r = client.patch(f"/api/orders/{oid}/status", json={"status": status})
        assert r.status_code == 200
        assert r.json()["status"] == status

    assert client.patch(f"/api/orders/{oid}/status", json={"status": "bogus"}).status_code == 422
    assert client.get("/api/orders/999999").status_code == 404
    assert client.patch("/api/orders/999999/status", json={"status": "delivered"}).status_code == 404


def test_order_payment_note_delivery_and_events(client):
    oid = make_order("4001", status="pending", total=1000)

    r = client.patch(f"/api/orders/{oid}/status", json={"status": "confirmed"})
    assert r.json()["status"] == "confirmed"
    assert [e["label"] for e in r.json()["events"]] == ["Order confirmed"]

    # Non-status changes (payment, note, delivery) must NOT pollute the status event log.
    r = client.post(f"/api/orders/{oid}/payment", json={"amount": 400, "note": "bKash"})
    assert r.status_code == 200
    assert r.json()["paid_amount"] == 400
    assert [e["label"] for e in r.json()["events"]] == ["Order confirmed"]
    assert client.post(f"/api/orders/{oid}/payment", json={"amount": 0}).status_code == 422

    r = client.patch(f"/api/orders/{oid}/note", json={"merchant_note": "Call before delivery"})
    assert r.json()["merchant_note"] == "Call before delivery"
    assert [e["label"] for e in r.json()["events"]] == ["Order confirmed"]

    r = client.put(
        f"/api/orders/{oid}/delivery",
        json={
            "customer_name": "New Name",
            "customer_phone": "01700000000",
            "customer_address": "House 9, Uttara",
            "city": "Dhaka",
            "delivery_fee": 60,
        },
    )
    body = r.json()
    assert body["customer_name"] == "New Name"
    assert body["delivery_fee"] == 60
    assert body["total"] == 1060
    assert [e["label"] for e in body["events"]] == ["Order confirmed"]
    assert (
        client.put(
            f"/api/orders/{oid}/delivery",
            json={"customer_name": "", "customer_phone": "", "delivery_fee": 0},
        ).status_code
        == 422
    )


def test_order_items_edit_add_and_remove(client):
    oid = make_order(
        "4101",
        status="pending",
        total=350,
        items=[OrderItem(product_id=None, name="Old Item", variant="", image="", price=350, qty=1)],
    )
    item_id = client.get(f"/api/orders/{oid}").json()["items"][0]["id"]

    r = client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 500, "qty": 2})
    assert r.status_code == 200
    assert r.json()["subtotal"] == 1000 and r.json()["total"] == 1000
    assert r.json()["events"] == []  # line edits are not order-status events
    assert client.patch(f"/api/orders/{oid}/items/{item_id}", json={"price": 0, "qty": 0}).status_code == 422
    assert client.patch("/api/orders/999999/items/1", json={"price": 10, "qty": 1}).status_code == 404

    product = client.post(
        "/api/products", json={"name": "Sandalwood Brush", "price": 250, "category": "Combs"}
    ).json()
    r = client.post(f"/api/orders/{oid}/items", json={"product_id": product["id"], "qty": 2})
    body = r.json()
    assert len(body["items"]) == 2
    assert body["subtotal"] == 1500 and body["total"] == 1500
    added = body["items"][-1]
    assert added["name"] == "Sandalwood Brush" and added["price"] == 250 and added["qty"] == 2
    assert body["events"] == []
    assert client.post(f"/api/orders/{oid}/items", json={"product_id": 999999, "qty": 1}).status_code == 404

    r = client.delete(f"/api/orders/{oid}/items/{added['id']}")
    body = r.json()
    assert len(body["items"]) == 1 and body["subtotal"] == 1000
    assert body["events"] == []
    assert client.delete(f"/api/orders/{oid}/items/{added['id']}").status_code == 404


def test_orders_pagination(client):
    for i in range(12):
        make_order(str(3001 + i), status="pending", total=100 + i, minutes_ago=100 - i)

    p1 = client.get("/api/orders", params={"per": 5, "page": 1}).json()
    assert p1["total"] == 12 and p1["pages"] == 3 and len(p1["items"]) == 5
    p2 = client.get("/api/orders", params={"per": 5, "page": 2}).json()
    assert len(p2["items"]) == 5 and p2["page"] == 2
    clamped = client.get("/api/orders", params={"per": 5, "page": 99}).json()
    assert clamped["page"] == 3 and len(clamped["items"]) == 2


def test_received_money_can_be_corrected(client):
    oid = make_order("4101", status="delivered", total=1000)
    url = f"/api/orders/{oid}"
    before = client.get(url).json()
    client.post(f"{url}/payment", json={"amount": before["total"]})
    r = client.put(f"{url}/payment", json={"paid_amount": 50})
    assert r.status_code == 200 and r.json()["paid_amount"] == 50
    assert r.json()["events"] == before["events"]
    assert client.put(f"{url}/payment", json={"paid_amount": before["total"] + 1}).status_code == 422
    assert client.put(f"{url}/payment", json={"paid_amount": -1}).status_code == 422
    assert client.put(f"{url}/payment", json={"paid_amount": 0}).json()["paid_amount"] == 0


def test_paying_twice_from_two_tabs_counts_once(client):
    oid = make_order("4102", status="delivered", total=1000)
    url = f"/api/orders/{oid}/payment"
    assert client.post(url, json={"amount": 400}).status_code == 200
    r = client.post(url, json={"amount": 1000})
    assert r.status_code == 409 and r.json()["detail"] == "Only Tk 600 is still to get"
    assert client.post(url, json={"amount": 600}).json()["paid_amount"] == 1000
    assert client.post(url, json={"amount": 1}).status_code == 409


def test_orders_money_filter(client):
    make_order("5001", status="delivered", total=1000, paid_amount=0, minutes_ago=50)
    make_order("5002", status="delivered", total=1000, paid_amount=400, minutes_ago=40)
    make_order("5003", status="delivered", total=1000, paid_amount=1200, minutes_ago=30)
    make_order("5004", status="delivered", total=1000, paid_amount=1000, minutes_ago=20)
    make_order("5005", status="shipped", total=1000, paid_amount=0, minutes_ago=10)

    body = client.get("/api/orders", params={"status": "money"}).json()
    assert body["total"] == 3
    assert {i["order_no"] for i in body["items"]} == {"5001", "5002", "5003"}


def test_orders_putback_filter(client):
    pid = client.post(
        "/api/products", json={"name": "Sandalwood Brush", "price": 250, "category": "Combs"}
    ).json()["id"]
    def item(deducted_qty=1, product_id=pid):
        return OrderItem(
            product_id=product_id, name="Sandalwood Brush", variant="", image="",
            price=250, qty=1, deducted_qty=deducted_qty,
        )

    make_order("5101", status="returned", items=[item()], minutes_ago=50)
    make_order("5102", status="cancelled", items=[item()], minutes_ago=40)
    make_order("5103", status="returned", items=[item(deducted_qty=0)], minutes_ago=30)
    make_order("5104", status="cancelled", items=[item(product_id=None)], minutes_ago=20)
    make_order("5105", status="delivered", items=[item()], minutes_ago=10)

    body = client.get("/api/orders", params={"status": "putback"}).json()
    assert body["total"] == 2
    assert {i["order_no"] for i in body["items"]} == {"5101", "5102"}


def test_orders_todo(client):
    make_order("6001", status="pending", total=500, minutes_ago=110)
    make_order("6002", status="pending", total=500, minutes_ago=100)
    make_order("6003", status="confirmed", total=300, minutes_ago=90)
    make_order("6004", status="shipped", total=1000, paid_amount=300, minutes_ago=80)
    make_order("6005", status="shipped", total=500, paid_amount=0, minutes_ago=70)
    make_order("6006", status="delivered", total=1000, paid_amount=0, minutes_ago=60)
    make_order("6007", status="delivered", total=800, paid_amount=800, minutes_ago=50)
    make_order("6008", status="delivered", total=500, paid_amount=560, minutes_ago=40)
    make_order("6009", status="cancelled", total=400, paid_amount=0, minutes_ago=30)

    body = client.get("/api/orders").json()
    assert body["todo"] == {
        "call": 2, "pack": 1, "courier": 2, "money": 2, "putback": 0,
        "money_due": 1000, "courier_due": 1200,
    }

    filtered = client.get("/api/orders", params={"q": "zzzzz", "status": "delivered"}).json()
    assert filtered["total"] == 0
    assert filtered["todo"] == body["todo"]


def test_orders_sort_by_name_and_status(client):
    make_order("7001", status="delivered", name="karim", minutes_ago=50)
    make_order("7002", status="pending", name="Zara", minutes_ago=40)
    make_order("7003", status="shipped", name="Anika", minutes_ago=30)
    make_order("7004", status="cancelled", name="Karim", minutes_ago=20)
    make_order("7005", status="confirmed", name="Babul", minutes_ago=10)

    def numbers(sort):
        res = client.get("/api/orders", params={"sort": sort})
        assert res.status_code == 200, res.text
        return [i["order_no"] for i in res.json()["items"]]

    assert numbers("name_asc") == ["7003", "7005", "7004", "7001", "7002"]
    assert numbers("name_desc") == ["7002", "7004", "7001", "7005", "7003"]
    assert numbers("status_asc") == ["7002", "7005", "7003", "7001", "7004"]
    assert numbers("status_desc") == ["7004", "7001", "7003", "7005", "7002"]
    assert client.get("/api/orders", params={"sort": "nope"}).status_code == 422
