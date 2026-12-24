def add(client, name, **extra):
    r = client.post("/api/categories", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def add_product(client, name, category):
    r = client.post("/api/products", json={"name": name, "price": 100, "category": category})
    assert r.status_code == 201, r.text
    return r.json()


def names(client):
    return [c["name"] for c in client.get("/api/categories").json()["items"]]


def test_create_list_and_counts(client):
    face = add(client, "  Face   Care ", bn="মুখের যত্ন")
    assert face["name"] == "Face Care" and face["slug"] == "face-care"
    assert face["visible"] is True and face["products"] == 0
    assert add(client, "মেকআপ")["slug"] == "category"
    add_product(client, "Serum", "Face Care")
    add_product(client, "Loose item", "")

    body = client.get("/api/categories").json()
    assert body["total"] == 2 and body["uncategorized"] == 1
    assert [(c["name"], c["products"]) for c in body["items"]] == [("Face Care", 1), ("মেকআপ", 0)]


def test_names_are_validated_and_unique(client):
    face = add(client, "Face")
    lip = add(client, "Lip")
    assert client.post("/api/categories", json={"name": "FACE"}).status_code == 409
    assert client.patch(f"/api/categories/{lip['id']}", json={"name": "face"}).status_code == 409
    for bad in ("", "   ", "all", "x" * 81, None):
        assert client.post("/api/categories", json={"name": bad}).status_code == 422
        assert client.patch(f"/api/categories/{face['id']}", json={"name": bad}).status_code == 422
    assert client.patch("/api/categories/999999", json={"name": "Nope"}).status_code == 404


def test_saving_a_product_registers_or_reuses_its_category(client):
    add(client, "Face")
    assert add_product(client, "A", "face")["category"] == "Face"
    assert add_product(client, "B", "Hair  Tools")["category"] == "Hair Tools"
    assert names(client) == ["Face", "Hair Tools"]


def test_rename_carries_products_and_keeps_slug(client):
    face = add(client, "Face")
    pid = add_product(client, "Serum", "Face")["id"]
    r = client.patch(f"/api/categories/{face['id']}", json={"name": "Skin"})
    assert r.status_code == 200
    assert r.json()["name"] == "Skin" and r.json()["slug"] == "face" and r.json()["products"] == 1
    assert client.get(f"/api/products/{pid}").json()["category"] == "Skin"
    # case-only rename of the same category is allowed
    assert client.patch(f"/api/categories/{face['id']}", json={"name": "SKIN"}).status_code == 200
    assert client.get(f"/api/products/{pid}").json()["category"] == "SKIN"


def test_patch_changes_only_sent_fields(client):
    face = add(client, "Face", bn="মুখ", img="/uploads/a.jpg")
    body = client.patch(f"/api/categories/{face['id']}", json={"visible": False}).json()
    assert body["visible"] is False
    assert (body["name"], body["bn"], body["img"]) == ("Face", "মুখ", "/uploads/a.jpg")


def test_reorder_applies_everywhere(client):
    ids = {n: add(client, n)["id"] for n in ("A", "B", "C")}
    r = client.put("/api/categories/order", json={"ids": [ids["C"], ids["A"], ids["B"]]})
    assert r.status_code == 204
    assert names(client) == ["C", "A", "B"]
    assert client.get("/api/products").json()["categories"] == ["C", "A", "B"]
    assert client.get("/api/stock").json()["categories"] == ["C", "A", "B"]
    # stale or duplicated lists are refused and change nothing
    for bad in ([ids["A"], ids["B"]], [ids["A"], ids["A"], ids["B"], ids["C"]]):
        assert client.put("/api/categories/order", json={"ids": bad}).status_code == 409
    assert names(client) == ["C", "A", "B"]


def test_delete_never_deletes_products(client):
    face, skin, lip = add(client, "Face"), add(client, "Skin"), add(client, "Lip")
    pid = add_product(client, "Serum", "Face")["id"]
    url = f"/api/categories/{face['id']}"

    assert client.delete(url).status_code == 409
    assert client.delete(url, params={"move_to": face["id"]}).status_code == 422
    assert client.delete(url, params={"move_to": 999999}).status_code == 404
    assert client.get(f"/api/products/{pid}").json()["category"] == "Face"

    assert client.delete(url, params={"move_to": skin["id"]}).status_code == 204
    assert client.get(f"/api/products/{pid}").json()["category"] == "Skin"

    assert client.delete(f"/api/categories/{skin['id']}", params={"uncategorize": True}).status_code == 204
    assert client.get(f"/api/products/{pid}").json()["category"] == ""
    assert client.get("/api/categories").json()["uncategorized"] == 1

    assert client.delete(f"/api/categories/{lip['id']}").status_code == 204
    assert names(client) == []
