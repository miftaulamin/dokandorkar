import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.db import SessionLocal, engine
from app.models import Category, Merchant, Order, OrderItem

DELIVERY_DEFAULTS = {
    "mode": "custom",
    "from_district": "",
    "weight_g": 500,
    "same_fee": 60,
    "other_fee": 120,
    "special": [],
    "fixes": {},
    "free_over": 0,
    "same_days": "",
    "other_days": "",
}


@pytest.fixture(autouse=True)
def _clean_store():
    def _wipe():
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM courier_rates"))
            conn.execute(text("DELETE FROM delivery_settings"))
            conn.execute(text("DELETE FROM merchants WHERE id <> 1"))
        with SessionLocal() as db:
            merchant = db.get(Merchant, 1)
            merchant.name = "FreshBazaar"
            merchant.slug = "freshbazaar"
            merchant.tagline = ""
            merchant.logo = ""
            merchant.icon = ""
            merchant.phone = ""
            merchant.whatsapp = ""
            merchant.email = ""
            merchant.address = ""
            merchant.hours = ""
            merchant.language = "bn"
            merchant.show_sold = False
            merchant.ask_email = False
            merchant.banners = {"main": [], "side": None}
            db.commit()

    _wipe()
    yield
    _wipe()


def save_delivery(client, **fields):
    r = client.put("/api/delivery", json={**DELIVERY_DEFAULTS, **fields})
    assert r.status_code == 200, r.text
    return r.json()


def make_product(client, **overrides):
    data = {
        "name": overrides.pop("name", f"Product {uuid.uuid4().hex[:8]}"),
        "price": 350,
        "stock": 5,
        "status": "published",
        "category": "Face",
    }
    data.update(overrides)
    r = client.post("/api/products", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def base_order(items, expected_total, **overrides):
    data = {
        "request_key": str(uuid.uuid4()),
        "name": "Nusrat Jahan",
        "phone": "01712345678",
        "email": "",
        "district": "Dhaka City",
        "address": "House 12, Road 5, Dhanmondi",
        "note": "",
        "items": items,
        "expected_total": expected_total,
    }
    data.update(overrides)
    return data


def make_order_row(order_no, status="pending", product_id=None, qty=1):
    with SessionLocal() as db:
        order = Order(
            merchant_id=1,
            order_no=str(order_no),
            customer_name="Old Customer",
            customer_phone="01700000000",
            customer_address="Old address",
            city="Dhaka City",
            status=status,
            payment_method="cod",
            subtotal=350,
            delivery_fee=0,
            total=350,
            items=[
                OrderItem(
                    product_id=product_id,
                    name="Old Item",
                    variant="",
                    image="",
                    price=350,
                    qty=qty,
                )
            ],
        )
        db.add(order)
        db.commit()
        return order.id


def order_count():
    with SessionLocal() as db:
        return db.query(Order).count()


def store_order_count():
    with SessionLocal() as db:
        return db.query(Order).filter(Order.request_key.is_not(None)).count()


# ===== shop =====


def test_shop_endpoint_and_categories(client):
    save_delivery(
        client,
        from_district="Dhaka City",
        same_days="1-2 days",
        other_days="3-5 days",
        free_over=1500,
    )
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        merchant.name = "Fresh Bazaar"
        merchant.tagline = "Good things"
        merchant.logo = "/uploads/logo.png"
        merchant.icon = "🛍️"
        merchant.phone = "01700000000"
        merchant.whatsapp = "01800000000"
        merchant.email = "shop@example.com"
        merchant.address = "Dhaka"
        merchant.hours = "9-9"
        merchant.language = "en"
        merchant.ask_email = True
        db.commit()

    c1 = client.post("/api/categories", json={"name": "Face", "bn": "মুখ", "position": 2}).json()
    c2 = client.post("/api/categories", json={"name": "Hair", "position": 1}).json()
    hidden = client.post("/api/categories", json={"name": "Hidden", "visible": False}).json()
    client.post("/api/categories", json={"name": "Empty"})
    with SessionLocal() as db:
        db.query(Category).filter(Category.name == "Face").update({"position": 2})
        db.query(Category).filter(Category.name == "Hair").update({"position": 1})
        db.commit()

    p_old = make_product(
        client, name="Old Face", price=200, category="Face", img="/uploads/old.png"
    )
    p_new = make_product(
        client,
        name="New Face",
        price=300,
        category="Face",
        img="",
        photos=["/uploads/new2.png", "/uploads/new1.png"],
    )
    make_product(client, name="Hair One", price=100, category="Hair", img="/uploads/hair.png")
    make_product(
        client, name="Draft Face", price=100, category="Face", status="draft", img="/uploads/draft.png"
    )
    client.patch(f"/api/products/{p_old['id']}/status", json={"status": "published"})

    r = client.get("/api/store/freshbazaar")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {
        "slug", "name", "tagline", "logo", "icon", "phone", "whatsapp", "email",
        "address", "hours", "language", "ask_email", "banners", "categories", "delivery", "districts", "district_fees",
    }
    assert body["slug"] == "freshbazaar"
    assert body["name"] == "Fresh Bazaar"
    assert body["tagline"] == "Good things"
    assert body["ask_email"] is True
    assert body["language"] == "en"
    assert [c["name"] for c in body["categories"]] == ["Hair", "Face"]
    assert body["categories"][0] == {
        "name": "Hair", "bn": "", "slug": "hair", "img": "/uploads/hair.png", "count": 1,
    }
    assert body["categories"][1]["name"] == "Face"
    assert body["categories"][1]["bn"] == "মুখ"
    assert body["categories"][1]["count"] == 2  # drafts do not count
    assert body["categories"][1]["img"] == "/uploads/new2.png"  # newest published product image
    assert set(body["delivery"]) == {"free_over", "from_district", "same_days", "other_days"}
    assert body["delivery"] == {
        "free_over": 1500,
        "from_district": "Dhaka City",
        "same_days": "1-2 days",
        "other_days": "3-5 days",
    }
    assert "Dhaka City" in body["districts"] and len(body["districts"]) == 65
    assert set(body["district_fees"]) == set(body["districts"])
    for district in body["districts"][:3] + ["Dhaka City"]:
        quote = client.get(f"/api/store/{body['slug']}/quote", params={"district": district, "subtotal": 0})
        assert quote.json()["normal_fee"] == body["district_fees"][district]
    raw = r.text
    for hidden in ("courier_cost", "same_fee", "other_fee", "special", "fixes", "stock", "draft"):
        assert hidden not in raw

    # A category's own image wins over the product fallback.
    client.patch(f"/api/categories/{c1['id']}", json={"name": "Face", "img": "/uploads/face.png"})
    body2 = client.get("/api/store/freshbazaar").json()
    face = [c for c in body2["categories"] if c["name"] == "Face"][0]
    assert face["img"] == "/uploads/face.png"


def test_unknown_shop_is_404_everywhere(client):
    for method, url, kwargs in [
        ("get", "/api/store/nope", {}),
        ("get", "/api/store/nope/products", {}),
        ("get", "/api/store/nope/products/anything", {}),
        ("get", "/api/store/nope/quote", {"params": {"district": "Dhaka City", "subtotal": 100}}),
        ("post", "/api/store/nope/orders", {"json": base_order([{"product_id": 1, "option": "", "qty": 1}], 100)}),
    ]:
        r = getattr(client, method)(url, **kwargs)
        assert r.status_code == 404, (url, r.text)
        assert r.json()["detail"] == "Shop not found"


# ===== products =====


def test_products_list_fields_order_stock_held_bestseller_and_sold(client):
    save_delivery(client)
    save_delivery(client, from_district="Khulna")
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        merchant.show_sold = True
        db.commit()

    c_visible = client.post("/api/categories", json={"name": "Face"}).json()
    client.post("/api/categories", json={"name": "Hidden", "visible": False})
    p1 = make_product(
        client,
        name="First",
        price=350,
        compare_price=390,
        stock=30,
        featured=True,
        category="Face",
        img="/uploads/a.png",
        photos=["/uploads/b.png", "/uploads/a.png"],
    )
    p2 = make_product(
        client,
        name="Second",
        price=500,
        compare_price=400,
        stock=5,
        category="Hidden",
        img="",
    )
    p3 = make_product(client, name="Third", price=100, stock=0, category="Missing")
    with SessionLocal() as db:
        category_row = db.query(Category).filter(Category.name == "Missing").one()
        db.delete(category_row)
        db.commit()
    draft = make_product(client, name="Draft", price=100, stock=9, category="Face", status="draft")

    # p1 is held by a confirmed order (2 pieces); p2 is sold 3 and delivered 2.
    make_order_row("1", status="confirmed", product_id=p1["id"], qty=2)
    make_order_row("2", status="shipped", product_id=p2["id"], qty=3)
    make_order_row("3", status="delivered", product_id=p2["id"], qty=2)
    make_order_row("4", status="pending", product_id=p2["id"], qty=4)

    r = client.get("/api/store/freshbazaar/products")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"items"}
    items = body["items"]
    assert [i["id"] for i in items] == [p3["id"], p2["id"], p1["id"]]  # newest first, no draft
    by_id = {i["id"]: i for i in items}
    expected_keys = {
        "id", "slug", "name", "bn", "brand", "category", "category_slug", "price",
        "compare_price", "img", "featured", "bestseller", "has_options", "max_qty", "sold",
    }
    for item in items:
        assert set(item) == expected_keys
    assert by_id[p1["id"]]["compare_price"] == 390
    assert by_id[p2["id"]]["compare_price"] == 0  # not greater than price
    assert by_id[p1["id"]]["max_qty"] == 20  # clamped to 20, exact 28 held stock not leaked
    assert by_id[p2["id"]]["max_qty"] == 5  # pending order does not hold stock
    assert by_id[p3["id"]]["max_qty"] == 0
    assert by_id[p1["id"]]["category_slug"] == c_visible["slug"]
    assert by_id[p2["id"]]["category_slug"] == ""
    assert by_id[p3["id"]]["category_slug"] == ""
    assert by_id[p1["id"]]["img"] == "/uploads/a.png"
    assert by_id[p2["id"]]["img"] == ""
    assert by_id[p1["id"]]["featured"] is True
    assert by_id[p1["id"]]["bestseller"] is False
    assert by_id[p2["id"]]["bestseller"] is True
    assert by_id[p1["id"]]["sold"] == 0
    assert by_id[p2["id"]]["sold"] == 5
    assert draft["id"] not in by_id

    raw = r.text
    assert "stock" not in raw and "courier_cost" not in raw and "mode" not in raw

    # With show_sold off, sold is null for every product.
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        merchant.show_sold = False
        db.commit()
    items2 = client.get("/api/store/freshbazaar/products").json()["items"]
    assert all(i["sold"] is None for i in items2)


def test_bestseller_is_top_eight_out_orders_only(client):
    last = None
    products = []
    for i in range(10):
        p = make_product(client, name=f"Bestsell {i}", price=100, stock=5)
        products.append(p)
        if i < 9:
            make_order_row(f"b{i}", status="shipped" if i % 2 else "delivered", product_id=p["id"], qty=i + 1)
            last = p
    # A pending order with many pieces must not make a product a bestseller.
    pending = make_product(client, name="Pending Only", price=100, stock=5)
    make_order_row("pending", status="pending", product_id=pending["id"], qty=99)

    items = client.get("/api/store/freshbazaar/products").json()["items"]
    best = {i["name"] for i in items if i["bestseller"]}
    assert best == {f"Bestsell {i}" for i in range(1, 9)}  # top 8: 9 down to 2 pieces
    assert "Pending Only" not in best
    assert "Bestsell 0" not in best and "Bestsell 9" not in best


def test_max_qty_goes_down_with_confirmed_hold_and_never_shows_stock(client):
    p = make_product(client, name="Held", price=250, stock=4)
    make_order_row("h1", status="confirmed", product_id=p["id"], qty=3)
    item = client.get("/api/store/freshbazaar/products").json()["items"][0]
    assert item["max_qty"] == 1
    make_order_row("h2", status="confirmed", product_id=p["id"], qty=1)
    item = client.get("/api/store/freshbazaar/products").json()["items"][0]
    assert item["max_qty"] == 0
    assert "stock" not in item


# ===== product detail =====


def test_product_detail_photos_options_and_no_leaks(client):
    p = make_product(
        client,
        name="Lipstick",
        bn="লিপস্টিক",
        brand="Glow",
        description="Line one\nLine two",
        price=350,
        compare_price=400,
        stock=7,
        img="/uploads/main.png",
        photos=["/uploads/main.png", "", "/uploads/second.png", "/uploads/main.png", "  "],
        seo_title="Lipstick SEO",
        seo_desc="Nice lipstick",
        variants=[
            {"name": " Red ", "price": 380, "stock": 99, "img": "/uploads/red.png"},
            {"name": "Red", "price": 999, "stock": 0, "img": "/uploads/other.png"},
            {"name": "Pink", "price": 0, "stock": 50, "img": ""},
            {"name": "   ", "price": 500, "stock": 1, "img": ""},
            {"name": "Blue", "price": 0, "stock": 0, "img": "/uploads/blue.png"},
        ],
    )
    make_order_row("hold", status="confirmed", product_id=p["id"], qty=2)
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        merchant.show_sold = True
        db.commit()
    make_order_row("sold", status="delivered", product_id=p["id"], qty=3)

    r = client.get(f"/api/store/freshbazaar/products/{p['slug']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {
        "id", "slug", "name", "bn", "brand", "category", "category_slug", "price",
        "compare_price", "img", "featured", "bestseller", "has_options", "max_qty", "sold",
        "description", "photos", "options", "seo_title", "seo_desc",
    }
    assert body["description"] == "Line one\nLine two"
    assert body["photos"] == ["/uploads/main.png", "/uploads/second.png"]
    assert body["options"] == [
        {"name": "Red", "price": 380, "img": "/uploads/red.png"},
        {"name": "Pink", "price": 350, "img": ""},
        {"name": "Blue", "price": 350, "img": "/uploads/blue.png"},
    ]
    assert body["has_options"] is True
    assert body["max_qty"] == 5  # stock 7 - held 2; variant stocks are ignored
    assert body["sold"] == 3
    assert body["seo_title"] == "Lipstick SEO"
    assert body["seo_desc"] == "Nice lipstick"
    raw = r.text
    assert "stock" not in raw and "courier_cost" not in raw and "mode" not in raw

    # A product with only blank option names has no options.
    plain = make_product(
        client,
        name="Plain",
        price=120,
        stock=2,
        variants=[{"name": " ", "price": 200, "stock": 1, "img": ""}],
    )
    plain_body = client.get(f"/api/store/freshbazaar/products/{plain['slug']}").json()
    assert plain_body["options"] == []
    assert plain_body["has_options"] is False


def test_product_detail_draft_and_missing_are_404(client):
    draft = make_product(client, name="Hidden Draft", price=100, stock=2, status="draft")
    r = client.get(f"/api/store/freshbazaar/products/{draft['slug']}")
    assert r.status_code == 404
    assert r.json()["detail"] == "Product not found"
    r = client.get("/api/store/freshbazaar/products/does-not-exist")
    assert r.status_code == 404
    assert r.json()["detail"] == "Product not found"


# ===== quote =====


def test_store_quote_matches_delivery_quote_and_hides_internal_fields(client):
    save_delivery(
        client,
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
        free_over=1000,
        same_days="same days",
        other_days="other days",
    )
    cases = [("Khulna", 500), ("Sylhet", 500), ("Dhaka City", 999), ("Dhaka City", 1000)]
    for district, subtotal in cases:
        store = client.get(
            "/api/store/freshbazaar/quote", params={"district": district, "subtotal": subtotal}
        )
        delivery = client.get(
            "/api/delivery/quote", params={"district": district, "subtotal": subtotal}
        )
        assert store.status_code == 200, store.text
        assert delivery.status_code == 200, delivery.text
        sb = store.json()
        db = delivery.json()
        assert set(sb) == {"fee", "normal_fee", "free", "days"}
        assert sb == {
            "fee": db["fee"],
            "normal_fee": db["normal_fee"],
            "free": db["free"],
            "days": db["days"],
        }
        assert "mode" not in sb and "courier_cost" not in sb

    assert client.get(
        "/api/store/freshbazaar/quote", params={"district": "Nowhere", "subtotal": 500}
    ).status_code == 422
    assert client.get(
        "/api/store/freshbazaar/quote", params={"district": "Khulna", "subtotal": -1}
    ).status_code == 422


# ===== orders =====


def test_create_order_saves_and_appears_in_panel(client):
    save_delivery(
        client,
        from_district="Khulna",
        same_fee=60,
        other_fee=120,
        same_days="1-2 days",
        other_days="3-5 days",
    )
    product = make_product(
        client,
        name="Face Wash",
        price=300,
        stock=10,
        img="/uploads/wash.png",
        photos=["/uploads/wash.png"],
    )
    key = str(uuid.uuid4())
    payload = base_order(
        [{"product_id": product["id"], "option": "", "qty": 2}],
        expected_total=720,  # 600 + 120
        request_key=key,
        name="  Nusrat Jahan  ",
        phone="01712345678",
        email="  nusrat@example.com ",
        district="Dhaka City",
        address="  House 12, Road 5  ",
        note="  call before  ",
    )
    r = client.post("/api/store/freshbazaar/orders", json=payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {
        "order_no", "name", "phone", "district", "address",
        "subtotal", "delivery_fee", "total", "days", "items",
    }
    assert body == {
        "order_no": "1001",
        "name": "Nusrat Jahan",
        "phone": "01712345678",
        "district": "Dhaka City",
        "address": "House 12, Road 5",
        "subtotal": 600,
        "delivery_fee": 120,
        "total": 720,
        "days": "3-5 days",
        "items": [
            {"name": "Face Wash", "option": "", "image": "/uploads/wash.png", "price": 300, "qty": 2}
        ],
    }
    raw = r.text
    for hidden in ("stock", "courier_cost", "mode", "request_key"):
        assert hidden not in raw

    with SessionLocal() as db:
        order = db.query(Order).one()
        assert order.order_no == "1001"
        assert order.status == "pending"
        assert order.payment_method == "cod"
        assert order.city == "Dhaka City"
        assert order.customer_email == "nusrat@example.com"
        assert order.note == "call before"
        assert order.request_key == key
        assert order.subtotal == 600
        assert order.delivery_fee == 120
        assert order.discount == 0
        assert order.total == 720
        assert order.events[0]["label"] == "Order placed"
        assert order.events[0]["at"]
        assert len(order.events) == 1
        item = order.items[0]
        assert item.product_id == product["id"]
        assert item.name == "Face Wash"
        assert item.variant == ""
        assert item.image == "/uploads/wash.png"
        assert item.price == 300
        assert item.qty == 2
        assert item.deducted_qty == 0

    panel = client.get("/api/orders")
    assert panel.status_code == 200, panel.text
    listed = panel.json()["items"]
    assert len(listed) == 1
    assert listed[0]["order_no"] == "1001"
    assert listed[0]["customer_name"] == "Nusrat Jahan"
    assert listed[0]["customer_email"] == "nusrat@example.com"
    assert listed[0]["total"] == 720
    assert listed[0]["status"] == "pending"
    detail = client.get(f"/api/orders/{listed[0]['id']}").json()
    assert detail["customer_email"] == "nusrat@example.com"
    assert detail["items"][0]["price"] == 300


def test_order_option_rules_and_option_price_image(client):
    save_delivery(client)
    optioned = make_product(
        client,
        name="Shirt",
        price=500,
        stock=10,
        img="/uploads/shirt.png",
        variants=[
            {"name": "Red", "price": 550, "stock": 0, "img": "/uploads/red.png"},
            {"name": "Blue", "price": 0, "stock": 99, "img": ""},
        ],
    )
    plain = make_product(client, name="Plain", price=100, stock=10)

    def post(items, expected=0, key=None):
        return client.post(
            "/api/store/freshbazaar/orders",
            json=base_order(items, expected, request_key=key or str(uuid.uuid4())),
        )

    # Option required for a product with options.
    r = post([{"product_id": optioned["id"], "option": "", "qty": 1}])
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "items"
    assert detail["items"] == [
        {"product_id": optioned["id"], "option": "", "reason": "option", "max_qty": 10}
    ]
    assert detail["message"]

    # Unknown option name is rejected.
    r = post([{"product_id": optioned["id"], "option": "Green", "qty": 1}])
    assert r.status_code == 409
    assert r.json()["detail"]["items"][0]["reason"] == "option"

    # A product without options rejects an option name.
    r = post([{"product_id": plain["id"], "option": "Red", "qty": 1}])
    assert r.status_code == 409
    assert r.json()["detail"]["items"][0]["reason"] == "option"

    assert order_count() == 0

    # Valid options use variant price when > 0, otherwise product price; option image else product image.
    r = post(
        [
            {"product_id": optioned["id"], "option": " Red ", "qty": 1},
            {"product_id": optioned["id"], "option": "Blue", "qty": 2},
        ],
        expected=1670,  # 550 + 2*500 + 120 delivery
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["subtotal"] == 1550
    assert body["delivery_fee"] == 120
    assert body["items"] == [
        {"name": "Shirt", "option": "Red", "image": "/uploads/red.png", "price": 550, "qty": 1},
        {"name": "Shirt", "option": "Blue", "image": "/uploads/shirt.png", "price": 500, "qty": 2},
    ]


def test_merged_lines_combine_same_product_and_option(client):
    save_delivery(client)
    product = make_product(client, name="Soap", price=100, stock=10)
    other = make_product(client, name="Brush", price=50, stock=10)
    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [
                {"product_id": product["id"], "option": "", "qty": 2},
                {"product_id": other["id"], "option": "", "qty": 1},
                {"product_id": product["id"], "option": "", "qty": 3},
            ],
            expected_total=670,  # 5*100 + 50 + 120
        ),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["subtotal"] == 550
    assert len(body["items"]) == 2
    assert body["items"][0] == {
        "name": "Soap", "option": "", "image": "", "price": 100, "qty": 5,
    }
    assert body["items"][1]["qty"] == 1
    with SessionLocal() as db:
        order = db.query(Order).one()
        assert [(i.name, i.qty) for i in order.items] == [("Soap", 5), ("Brush", 1)]


def test_not_enough_stock_sold_out_gone_and_held_by_confirmed(client):
    save_delivery(client)
    low = make_product(client, name="Low", price=100, stock=3)
    out = make_product(client, name="Out", price=100, stock=0)
    draft = make_product(client, name="Draft", price=100, stock=5, status="draft")
    held = make_product(client, name="Held", price=100, stock=5)
    make_order_row("h", status="confirmed", product_id=held["id"], qty=4)

    with SessionLocal() as db:
        other_merchant = Merchant(id=2, name="Other", slug="other")
        db.add(other_merchant)
        db.commit()
        other_id = other_merchant.id
    # The panel API only creates for merchant 1, so insert an other-shop row directly.
    from app.models import Product

    with SessionLocal() as db:
        foreign = Product(
            merchant_id=other_id,
            name="Foreign",
            price=100,
            stock=5,
            status="published",
            slug="foreign-product",
        )
        db.add(foreign)
        db.commit()
        foreign_id = foreign.id

    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [
                {"product_id": low["id"], "option": "", "qty": 4},  # not enough (max 3)
                {"product_id": out["id"], "option": "", "qty": 1},  # sold out
                {"product_id": draft["id"], "option": "", "qty": 1},  # gone
                {"product_id": 999999, "option": "", "qty": 1},  # gone
                {"product_id": foreign_id, "option": "", "qty": 1},  # gone
                {"product_id": held["id"], "option": "", "qty": 2},  # only 1 free
            ],
            expected_total=0,
        ),
    )
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "items"
    reasons = {(p["product_id"], p["option"]): (p["reason"], p["max_qty"]) for p in detail["items"]}
    assert reasons[(low["id"], "")] == ("not_enough", 3)
    assert reasons[(out["id"], "")] == ("sold_out", 0)
    assert reasons[(draft["id"], "")] == ("gone", 0)
    assert reasons[(999999, "")] == ("gone", 0)
    assert reasons[(foreign_id, "")] == ("gone", 0)
    assert reasons[(held["id"], "")] == ("not_enough", 1)
    assert len(detail["items"]) == 6
    assert store_order_count() == 0

    # Stock across all lines of one product is totalled even with different options.
    optioned = make_product(
        client,
        name="Multi",
        price=100,
        stock=4,
        variants=[
            {"name": "A", "price": 0, "stock": 0, "img": ""},
            {"name": "B", "price": 0, "stock": 0, "img": ""},
        ],
    )
    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [
                {"product_id": optioned["id"], "option": "A", "qty": 3},
                {"product_id": optioned["id"], "option": "B", "qty": 2},
            ],
            expected_total=0,
        ),
    )
    assert r.status_code == 409
    items = r.json()["detail"]["items"]
    assert {(i["option"], i["reason"], i["max_qty"]) for i in items} == {
        ("A", "not_enough", 4),
        ("B", "not_enough", 4),
    }
    assert store_order_count() == 0

    # Exactly enough stock succeeds.
    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": low["id"], "option": "", "qty": 3}],
            expected_total=420,  # 300 + 120
        ),
    )
    assert r.status_code == 201, r.text
    assert store_order_count() == 1


def test_pending_order_does_not_hold_stock(client):
    save_delivery(client)
    product = make_product(client, name="Pending Stock", price=100, stock=2)
    # Two pending orders for the full stock both succeed because pending does not hold.
    for expected in (320, 320):  # 200 + 120
        r = client.post(
            "/api/store/freshbazaar/orders",
            json=base_order(
                [{"product_id": product["id"], "option": "", "qty": 2}],
                expected_total=expected,
            ),
        )
        assert r.status_code == 201, r.text
    assert order_count() == 2


def test_price_mismatch_saves_nothing_and_returns_new_total(client):
    save_delivery(client, from_district="Dhaka City", same_fee=60, other_fee=120)
    product = make_product(client, name="Pricey", price=400, stock=5)
    key = str(uuid.uuid4())
    payload = base_order(
        [{"product_id": product["id"], "option": "", "qty": 1}],
        expected_total=999,
        request_key=key,
    )
    r = client.post("/api/store/freshbazaar/orders", json=payload)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "price"
    assert detail["subtotal"] == 400
    assert detail["delivery_fee"] == 60
    assert detail["total"] == 460
    assert detail["message"]
    assert order_count() == 0

    # Nothing was saved, so retrying the same key with the right total creates the order.
    payload["expected_total"] = 460
    r2 = client.post("/api/store/freshbazaar/orders", json=payload)
    assert r2.status_code == 201, r2.text
    assert r2.json()["order_no"] == "1001"
    assert r2.json()["total"] == 460
    assert order_count() == 1


def test_repeated_request_key_returns_first_order_and_creates_nothing(client):
    save_delivery(client)
    product = make_product(client, name="Repeat", price=200, stock=5)
    key = str(uuid.uuid4())
    first_payload = base_order(
        [{"product_id": product["id"], "option": "", "qty": 1}],
        expected_total=320,
        request_key=key,
        name="First Name",
    )
    first = client.post("/api/store/freshbazaar/orders", json=first_payload)
    assert first.status_code == 201, first.text
    assert first.json()["order_no"] == "1001"

    # Same key (uppercase form) returns the first order even with changed details.
    second_payload = base_order(
        [{"product_id": product["id"], "option": "", "qty": 2}],
        expected_total=520,
        request_key=key.upper(),
        name="Second Name",
    )
    second = client.post("/api/store/freshbazaar/orders", json=second_payload)
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    assert order_count() == 1

    with SessionLocal() as db:
        order = db.query(Order).one()
        assert order.customer_name == "First Name"
        assert order.request_key == key


def test_order_numbers_first_1001_then_after_max_numeric_ignoring_non_numeric(client):
    save_delivery(client)
    product = make_product(client, name="Numbered", price=100, stock=50)

    def place(expected=220):
        r = client.post(
            "/api/store/freshbazaar/orders",
            json=base_order(
                [{"product_id": product["id"], "option": "", "qty": 1}],
                expected_total=expected,  # 100 + 120
            ),
        )
        assert r.status_code == 201, r.text
        return r.json()["order_no"]

    assert place() == "1001"
    make_order_row("2040")
    make_order_row("ABC-9")
    make_order_row("1001a")
    assert place() == "2041"


def test_order_numbers_ignore_non_numeric_only(client):
    save_delivery(client)
    product = make_product(client, name="Only Letters", price=100, stock=5)
    make_order_row("ORD-500")
    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": product["id"], "option": "", "qty": 1}],
            expected_total=220,
        ),
    )
    assert r.status_code == 201, r.text
    assert r.json()["order_no"] == "1001"


def test_free_delivery_and_delivery_days_in_order(client):
    save_delivery(
        client,
        from_district="Dhaka City",
        same_fee=60,
        other_fee=120,
        free_over=600,
        same_days="1-2 days",
        other_days="3-5 days",
    )
    product = make_product(client, name="Free Ship", price=500, stock=5)

    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": product["id"], "option": "", "qty": 2}],
            expected_total=1000,
            district="Dhaka City",
        ),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["subtotal"] == 1000
    assert body["delivery_fee"] == 0
    assert body["total"] == 1000
    assert body["days"] == "1-2 days"

    # Below the free threshold the fee is charged.
    r2 = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": product["id"], "option": "", "qty": 1}],
            expected_total=560,
            district="Dhaka City",
            email="customer@example.com",
        ),
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["delivery_fee"] == 60
    assert r2.json()["total"] == 560
    with SessionLocal() as db:
        orders = db.query(Order).order_by(Order.id).all()
        assert orders[1].customer_email == "customer@example.com"


def test_bangla_digit_phone_and_trimming(client):
    save_delivery(client)
    product = make_product(client, name="Phone Test", price=100, stock=5)
    r = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": product["id"], "option": "", "qty": 1}],
            expected_total=220,
            phone="০১৭১২৩৪৫৬৭৮",
        ),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone"] == "01712345678"
    with SessionLocal() as db:
        assert db.query(Order).one().customer_phone == "01712345678"

    # +880 form is normalized too.
    r2 = client.post(
        "/api/store/freshbazaar/orders",
        json=base_order(
            [{"product_id": product["id"], "option": "", "qty": 1}],
            expected_total=220,
            phone="+8801812345678",
        ),
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["phone"] == "01812345678"


def test_order_validation_bad_district_email_phone_and_ranges(client):
    save_delivery(client)
    product = make_product(client, name="Validation", price=100, stock=5)
    pid = product["id"]

    def post(**overrides):
        item = overrides.pop("items", [{"product_id": pid, "option": "", "qty": 1}])
        expected = overrides.pop("expected_total", 220)
        return client.post(
            "/api/store/freshbazaar/orders",
            json=base_order(item, expected, **overrides),
        )

    assert post(district="Atlantis").status_code == 422
    assert post(district="").status_code == 422
    assert post(email="not-an-email").status_code == 422
    assert post(email="a" * 190 + "@example.com").status_code == 422
    assert post(email="").status_code == 201  # email is optional
    assert post(phone="12345").status_code == 422
    assert post(phone="").status_code == 422
    assert post(name="   ").status_code == 422
    assert post(name="x" * 121).status_code == 422
    assert post(address="1234").status_code == 422
    assert post(address="x" * 501).status_code == 422
    assert post(note="x" * 301).status_code == 422
    assert post(items=[]).status_code == 422
    assert post(items=[{"product_id": pid, "option": "", "qty": 1}] * 31).status_code == 422
    assert post(items=[{"product_id": pid, "option": "", "qty": 0}]).status_code == 422
    assert post(items=[{"product_id": pid, "option": "", "qty": 21}]).status_code == 422
    assert post(request_key="not-a-uuid").status_code == 422
    # Valid edge values pass validation (and create an order).
    r = post()
    assert r.status_code == 201, r.text

    assert order_count() == 2  # one from the blank-email check above
