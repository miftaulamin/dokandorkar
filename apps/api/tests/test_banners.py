import pytest
from sqlalchemy import text

from app.db import SessionLocal, engine
from app.deps import get_merchant_id
from app.models import Merchant

EMPTY = {"main": [], "side": None}


def _wipe():
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM merchants WHERE id <> 1"))
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        if merchant is None:
            merchant = Merchant(id=1, name="FreshBazaar", slug="freshbazaar")
            db.add(merchant)
        merchant.name = "FreshBazaar"
        merchant.slug = "freshbazaar"
        merchant.banners = {"main": [], "side": None}
        db.commit()


@pytest.fixture(autouse=True)
def _fresh_banners():
    _wipe()
    yield
    _wipe()


def banner(**overrides):
    data = {
        "img": "/uploads/hero.jpg",
        "link": "/shop",
        "alt": "Summer sale",
        "w": 1600,
        "h": 900,
    }
    data.update(overrides)
    return data


def put_banners(client, main=None, side=None, include_side=True):
    body = {"main": main if main is not None else []}
    if include_side:
        body["side"] = side
    return client.put("/api/banners", json=body)


def test_default_is_empty(client):
    r = client.get("/api/banners")
    assert r.status_code == 200
    assert r.json() == EMPTY
    r = client.get("/api/store/freshbazaar")
    assert r.status_code == 200
    assert r.json()["banners"] == EMPTY


def test_save_and_reread(client):
    main = [
        banner(),
        banner(img="https://cdn.example.com/banner.webp", link="https://example.com/sale", alt="", w=0, h=0),
    ]
    side = banner(img="/uploads/side.png", link="/shop?category=face", alt="Face care", w=900, h=1010)
    r = put_banners(client, main=main, side=side)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"main": main, "side": side}
    assert client.get("/api/banners").json() == body
    assert client.get("/api/store/freshbazaar").json()["banners"] == body

    # Trims text fields.
    r = put_banners(
        client,
        main=[banner(img="  /uploads/hero.jpg  ", link="  /shop  ", alt="  Big sale  ")],
        side=banner(img="  https://cdn.example.com/s.png  ", link="  ", alt="  "),
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["main"][0] == banner(img="/uploads/hero.jpg", link="/shop", alt="Big sale")
    assert out["side"]["img"] == "https://cdn.example.com/s.png"
    assert out["side"]["link"] == "" and out["side"]["alt"] == ""

    # Clearing everything is allowed.
    r = put_banners(client)
    assert r.status_code == 200
    assert r.json() == EMPTY
    assert client.get("/api/banners").json() == EMPTY


def test_side_can_be_left_out(client):
    r = client.put("/api/banners", json={"main": [banner()]})
    assert r.status_code == 200, r.text
    assert r.json()["main"] == [banner()]
    assert r.json()["side"] is None


@pytest.mark.parametrize(
    "link",
    [
        "",
        "/",
        "/shop",
        "/shop?category=face",
        "/shop?category=new-in",
        "/shop?sale=true",
        "https://example.com/page",
        "https://example.com/a?b=1",
    ],
)
def test_good_links_accepted(client, link):
    r = put_banners(client, main=[banner(link=link)])
    assert r.status_code == 200, (link, r.text)
    assert r.json()["main"][0]["link"] == link


@pytest.mark.parametrize(
    "link",
    [
        "//evil.com",
        "/\\evil",
        "/shop\\bad",
        "javascript:alert(1)",
        "http://example.com",
        "shop",
        "uploads/x.png",
        "https://",
        "/shop\nnext",
        "//",
    ],
)
def test_bad_links_rejected(client, link):
    r = put_banners(client, main=[banner(link=link)])
    assert r.status_code == 422, (link, r.text)
    assert client.get("/api/banners").json() == EMPTY
    r = put_banners(client, side=banner(link=link))
    assert r.status_code == 422, (link, r.text)
    assert client.get("/api/banners").json() == EMPTY


@pytest.mark.parametrize(
    "img",
    ["", "   ", "javascript:alert(1)", "http://example.com/a.jpg", "/upload/a.jpg", "uploads/a.jpg", "/uploads/"],
)
def test_bad_images_rejected(client, img):
    if img == "/uploads/":
        r = put_banners(client, main=[banner(img=img)])
        assert r.status_code == 200, r.text
        return
    r = put_banners(client, main=[banner(img=img)])
    assert r.status_code == 422, (img, r.text)
    assert client.get("/api/banners").json() == EMPTY


def test_missing_image_rejected(client):
    r = put_banners(client, main=[{"link": "/shop"}])
    assert r.status_code == 422
    assert client.get("/api/banners").json() == EMPTY
    r = put_banners(client, side={"link": "/shop"})
    assert r.status_code == 422


@pytest.mark.parametrize("count,ok", [(6, True), (7, False)])
def test_main_limit(client, count, ok):
    main = [banner(img=f"/uploads/{i}.jpg") for i in range(count)]
    r = put_banners(client, main=main)
    assert r.status_code == (200 if ok else 422), r.text
    if ok:
        assert len(r.json()["main"]) == 6


def test_lengths_and_sizes(client):
    assert put_banners(client, main=[banner(alt="x" * 160)]).status_code == 200
    assert put_banners(client, main=[banner(alt="x" * 161)]).status_code == 422
    assert put_banners(client, main=[banner(img="/uploads/" + "a" * 491)]).status_code == 200
    assert put_banners(client, main=[banner(img="/uploads/" + "a" * 492)]).status_code == 422
    assert put_banners(client, main=[banner(link="/" + "a" * 499)]).status_code == 200
    assert put_banners(client, main=[banner(link="/" + "a" * 500)]).status_code == 422
    assert put_banners(client, main=[banner(w=0, h=0)]).status_code == 200
    assert put_banners(client, main=[banner(w=20000, h=20000)]).status_code == 200
    assert put_banners(client, main=[banner(w=-1)]).status_code == 422
    assert put_banners(client, main=[banner(h=-1)]).status_code == 422
    assert put_banners(client, main=[banner(w=20001)]).status_code == 422
    assert put_banners(client, main=[banner(h=20001)]).status_code == 422


def test_other_shop_cannot_see_or_change(client):
    mine = [banner(img="/uploads/mine.jpg")]
    assert put_banners(client, main=mine).status_code == 200
    with SessionLocal() as db:
        db.add(Merchant(id=2, name="Other", slug="other-shop"))
        db.commit()
    client.app.dependency_overrides[get_merchant_id] = lambda: 2
    try:
        assert client.get("/api/banners").json() == EMPTY
        theirs = [banner(img="/uploads/theirs.jpg", link="/shop?sale=true")]
        r = put_banners(client, main=theirs, side=banner(img="https://cdn.example.com/side.jpg"))
        assert r.status_code == 200, r.text
        assert r.json()["main"] == theirs
        assert r.json()["side"]["img"] == "https://cdn.example.com/side.jpg"
    finally:
        client.app.dependency_overrides[get_merchant_id] = lambda: 1
    # Shop 1 is untouched and shop 2's store reply is separate.
    assert client.get("/api/banners").json()["main"] == mine
    assert client.get("/api/banners").json()["side"] is None
    assert client.get("/api/store/other-shop").json()["banners"]["main"] == [
        banner(img="/uploads/theirs.jpg", link="/shop?sale=true")
    ]
    assert client.get("/api/store/freshbazaar").json()["banners"]["main"] == mine


@pytest.mark.parametrize(
    "broken,expected",
    [
        (None, EMPTY),
        ("oops", EMPTY),
        ([], EMPTY),
        ({}, EMPTY),
        ({"main": "nope", "side": "nope"}, EMPTY),
        ({"main": [None, 5, "x", {}, {"img": ""}]}, EMPTY),
        ({"main": [{"img": "javascript:x", "link": "/shop"}]}, EMPTY),
        ({"main": [{"img": "http://example.com/a.jpg"}]}, EMPTY),
        ({"main": [{"img": "x" * 501}]}, EMPTY),
        ({"main": [{"img": "/uploads/a.jpg"}], "side": {"img": ""}}, {"main": [banner(img="/uploads/a.jpg", link="", alt="", w=0, h=0)], "side": None}),
    ],
)
def test_broken_column_data_is_cleaned(client, broken, expected):
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        merchant.banners = broken
        db.commit()
    r = client.get("/api/banners")
    assert r.status_code == 200, r.text
    assert r.json() == expected
    r = client.get("/api/store/freshbazaar")
    assert r.status_code == 200, r.text
    assert r.json()["banners"] == expected


def test_broken_banner_fields_are_cleaned(client):
    broken = {
        "main": [
            {"img": "/uploads/a.jpg", "link": "//evil.com", "alt": 123, "w": "wide", "h": -5},
            {"img": "/uploads/b.jpg", "link": "/shop\\bad", "alt": "a" * 400, "w": 99999, "h": 12.9},
            {"img": "/uploads/c.jpg", "link": "https://example.com", "alt": " ok ", "w": True, "h": None},
            {"img": "/uploads/d.jpg", "link": "http://example.com"},
            {"img": "/uploads/e.jpg", "link": "javascript:alert(1)"},
            {"img": "/uploads/f.jpg", "link": "/shop", "alt": "last kept"},
            {"img": "/uploads/g.jpg", "link": "/shop", "alt": "over the limit"},
        ],
        "side": {"img": "/uploads/side.jpg", "link": "//evil.com", "alt": "side", "w": 900, "h": 1010},
    }
    with SessionLocal() as db:
        db.get(Merchant, 1).banners = broken
        db.commit()
    for url in ("/api/banners", "/api/store/freshbazaar"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.text)
        data = r.json() if url == "/api/banners" else r.json()["banners"]
        assert [b["img"] for b in data["main"]] == [
            "/uploads/a.jpg", "/uploads/b.jpg", "/uploads/c.jpg", "/uploads/d.jpg", "/uploads/e.jpg", "/uploads/f.jpg"
        ]
        assert data["main"][0] == {"img": "/uploads/a.jpg", "link": "", "alt": "", "w": 0, "h": 0}
        assert data["main"][1] == {"img": "/uploads/b.jpg", "link": "", "alt": "a" * 160, "w": 20000, "h": 12}
        assert data["main"][2] == {"img": "/uploads/c.jpg", "link": "https://example.com", "alt": "ok", "w": 0, "h": 0}
        assert data["main"][3]["link"] == "" and data["main"][4]["link"] == ""
        assert data["main"][5]["alt"] == "last kept"
        assert data["side"] == {"img": "/uploads/side.jpg", "link": "", "alt": "side", "w": 900, "h": 1010}


def test_missing_merchant_returns_404(client):
    client.app.dependency_overrides[get_merchant_id] = lambda: 999999
    try:
        r = client.get("/api/banners")
        assert r.status_code == 404
        assert r.json()["detail"] == "Shop not found"
        r = put_banners(client, main=[banner()])
        assert r.status_code == 404
        assert r.json()["detail"] == "Shop not found"
    finally:
        client.app.dependency_overrides[get_merchant_id] = lambda: 1
