from test_product_overview import mk_order, mk_product


def listed(client, **params):
    r = client.get("/api/products", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def names(body):
    return [i["name"] for i in body["items"]]


def test_counts_and_status_filters_use_pieces_left(client):
    plenty = mk_product(client, "Plenty", stock=50, price=300)
    low = mk_product(client, "Low", stock=10, price=100)
    mk_product(client, "Gone", stock=0, price=200)
    short = mk_product(client, "Short", stock=2, price=50)
    client.patch(f"/api/products/{plenty}/status", json={"status": "published"})
    mk_order("1", "confirmed", [(low, 4, 100), (low, 4, 100), (short, 5, 50)])
    mk_order("2", "pending", [(plenty, 49, 300)])  # not kept until confirmed

    body = listed(client)
    assert body["counts"] == {"all": 4, "shown": 1, "hidden": 3, "low": 1, "out": 2}
    by_name = {i["name"]: (i["stock"], i["held"], i["available"]) for i in body["items"]}
    assert by_name == {
        "Plenty": (50, 0, 50),
        "Low": (10, 8, 2),
        "Gone": (0, 0, 0),
        "Short": (2, 5, -3),
    }
    for status, expected in {
        "published": {"Plenty"},
        "draft": {"Low", "Gone", "Short"},
        "low": {"Low"},
        "out": {"Gone", "Short"},
    }.items():
        found = listed(client, status=status)
        assert set(names(found)) == expected
        assert found["total"] == len(expected)
        assert found["counts"] == body["counts"]  # other boxes keep their numbers

    assert names(listed(client, sort="stock")) == ["Short", "Gone", "Low", "Plenty"]
    assert names(listed(client, sort="price", dir="desc")) == ["Plenty", "Gone", "Low", "Short"]


def test_counts_follow_search_and_pages_are_clamped(client):
    mk_product(client, "Red comb", stock=0)
    mk_product(client, "Blue comb", stock=9)
    mk_product(client, "Mirror", stock=9)
    body = listed(client, q="comb")
    assert body["counts"] == {"all": 2, "shown": 0, "hidden": 2, "low": 0, "out": 1}
    assert body["total"] == 2
    last = listed(client, status="out", page=9, per=1)
    assert (last["page"], last["pages"], names(last)) == (1, 1, ["Red comb"])


def test_date_and_name_sorting(client):
    for name in ("banana", "Apple", "cherry"):
        mk_product(client, name)
    assert names(listed(client, sort="date", dir="desc")) == ["cherry", "Apple", "banana"]
    assert names(listed(client, sort="date", dir="asc")) == ["banana", "Apple", "cherry"]
    assert names(listed(client, sort="name")) == ["Apple", "banana", "cherry"]
