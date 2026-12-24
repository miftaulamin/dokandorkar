def make_product(client, name, price, stock, category="Face", brand="TestBrand"):
    r = client.post("/api/products", json={"name": name, "price": price, "stock": stock, "category": category, "brand": brand})
    assert r.status_code == 201
    return r.json()["id"]


def test_stock_list_counts_and_summary(client):
    make_product(client, "Out Item", 100, 0)
    make_product(client, "Low Item", 200, 2)
    make_product(client, "In Item A", 300, 10)
    make_product(client, "In Item B", 400, 20)

    r = client.get("/api/stock")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 4
    assert body["counts"] == {"all": 4, "in_stock": 2, "low": 1, "out": 1}
    summary = body["summary"]
    assert summary["products"] == 4
    assert summary["units"] == 32
    assert summary["low"] == 1 and summary["out"] == 1
    assert summary["value"] == 0 * 100 + 2 * 200 + 10 * 300 + 20 * 400
    assert summary["held"] == 0
    # priority sort: out first, then low, then in stock (lowest stock first)
    assert [i["name"] for i in body["items"]] == ["Out Item", "Low Item", "In Item A", "In Item B"]


def test_stock_filters_search_and_sort(client):
    make_product(client, "Alpha Brush", 350, 0, category="Combs")
    make_product(client, "Beta Comb", 250, 3, category="Combs")
    make_product(client, "Gamma Serum", 900, 25, category="Face")
    make_product(client, "Delta Cream", 700, 6, category="Face")

    out = client.get("/api/stock", params={"status": "out"}).json()
    assert out["total"] == 1 and out["items"][0]["name"] == "Alpha Brush"
    low = client.get("/api/stock", params={"status": "low"}).json()
    assert low["total"] == 1 and low["items"][0]["name"] == "Beta Comb"
    instock = client.get("/api/stock", params={"status": "in"}).json()
    assert instock["total"] == 2

    assert client.get("/api/stock", params={"q": "serum"}).json()["total"] == 1
    assert client.get("/api/stock", params={"q": "Combs"}).json()["total"] == 2
    assert client.get("/api/stock", params={"category": "Face"}).json()["total"] == 2

    # tab counts respect search + category, but not the active status tab
    combo = client.get("/api/stock", params={"category": "Face", "status": "low"}).json()
    assert combo["total"] == 0
    assert combo["counts"]["all"] == 2

    none = client.get("/api/stock", params={"q": "zzzzzz"}).json()
    assert none["total"] == 0 and none["counts"]["all"] == 0
    assert none["summary"]["products"] == 4  # summary cards stay global

    desc = client.get("/api/stock", params={"sort": "stock_desc"}).json()
    assert [i["stock"] for i in desc["items"]] == [25, 6, 3, 0]
    asc = client.get("/api/stock", params={"sort": "stock_asc"}).json()
    assert [i["stock"] for i in asc["items"]] == [0, 3, 6, 25]
    by_name = client.get("/api/stock", params={"sort": "name"}).json()
    assert [i["name"] for i in by_name["items"]] == ["Alpha Brush", "Beta Comb", "Delta Cream", "Gamma Serum"]
    by_value = client.get("/api/stock", params={"sort": "value_desc"}).json()
    assert [i["name"] for i in by_value["items"]] == ["Gamma Serum", "Delta Cream", "Beta Comb", "Alpha Brush"]
    by_value_asc = client.get("/api/stock", params={"sort": "value_asc"}).json()
    assert [i["name"] for i in by_value_asc["items"]] == ["Alpha Brush", "Beta Comb", "Delta Cream", "Gamma Serum"]
    name_desc = client.get("/api/stock", params={"sort": "name_desc"}).json()
    assert [i["name"] for i in name_desc["items"]] == ["Gamma Serum", "Delta Cream", "Beta Comb", "Alpha Brush"]

    paged = client.get("/api/stock", params={"per": 3, "page": 2}).json()
    assert paged["page"] == 2 and len(paged["items"]) == 1 and paged["pages"] == 2


def test_stock_update_records_movement(client):
    pid = make_product(client, "Rose Brush", 350, 10)

    r = client.patch(f"/api/stock/{pid}", json={"stock": 25, "note": "New shipment received"})
    assert r.status_code == 200
    body = r.json()
    assert body["product"]["stock"] == 25
    mv = body["movement"]
    assert mv["delta"] == 15 and mv["stock_before"] == 10 and mv["stock_after"] == 25
    assert mv["note"] == "New shipment received" and mv["product_name"] == "Rose Brush"

    # unchanged stock -> no movement recorded
    r = client.patch(f"/api/stock/{pid}", json={"stock": 25})
    assert r.status_code == 200 and r.json()["movement"] is None

    # negative adjustment
    r = client.patch(f"/api/stock/{pid}", json={"stock": 0, "note": "Sold out at counter"})
    mv2 = r.json()["movement"]
    assert mv2["delta"] == -25 and mv2["stock_before"] == 25 and mv2["stock_after"] == 0

    movements = client.get("/api/stock/movements").json()
    assert movements["total"] == 3
    assert [m["delta"] for m in movements["items"]] == [-25, 15, 10]
    assert movements["items"][-1]["reason"] == "opening"

    filtered = client.get("/api/stock/movements", params={"product_id": pid, "per": 1}).json()
    assert filtered["total"] == 3 and len(filtered["items"]) == 1

    assert client.patch(f"/api/stock/{pid}", json={"stock": -1}).status_code == 422
    assert client.patch("/api/stock/999999", json={"stock": 5}).status_code == 404
    assert client.get("/api/stock/movements", params={"product_id": 999999}).json()["total"] == 0
