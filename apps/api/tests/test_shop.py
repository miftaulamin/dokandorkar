import pytest

from app.db import SessionLocal
from app.deps import get_merchant_id
from app.models import Merchant

EMPTY_FIELDS = ("tagline", "logo", "phone", "whatsapp", "email", "address", "hours", "icon", "business_type")
CHOICES = {"language": "bn", "show_sold": False, "ask_email": False, "promo_box": True, "policy_tick": False}


def _reset_shop():
    with SessionLocal() as db:
        merchant = db.get(Merchant, 1)
        if merchant is None:
            merchant = Merchant(id=1, name="FreshBazaar", slug="freshbazaar")
            db.add(merchant)
        merchant.name = "FreshBazaar"
        merchant.slug = "freshbazaar"
        for field in EMPTY_FIELDS:
            setattr(merchant, field, "")
        for field, value in CHOICES.items():
            setattr(merchant, field, value)
        db.commit()


@pytest.fixture(autouse=True)
def _fresh_shop():
    _reset_shop()
    yield
    _reset_shop()


def put_shop(client, **fields):
    body = {"name": "FreshBazaar", **fields}
    return client.put("/api/shop", json=body)


def test_defaults(client):
    r = client.get("/api/shop")
    assert r.status_code == 200
    assert r.json() == {
        "name": "FreshBazaar",
        "tagline": "",
        "logo": "",
        "phone": "",
        "whatsapp": "",
        "email": "",
        "address": "",
        "hours": "",
        "icon": "",
        "business_type": "",
        **CHOICES,
        "slug": "freshbazaar",
    }


def test_full_save_and_reread(client):
    payload = {
        "name": "FreshBazaar",
        "tagline": "Fresh everyday",
        "logo": "/uploads/logo.png",
        "phone": "01712345678",
        "whatsapp": "01812345678",
        "email": "hello@freshbazaar.com",
        "address": "House 12, Road 5\nDhanmondi\nDhaka",
        "hours": "9am to 9pm",
        "icon": "/uploads/icon.png",
        "business_type": "Beauty and cosmetics",
        "language": "en",
        "show_sold": True,
        "ask_email": True,
        "promo_box": False,
        "policy_tick": True,
    }
    r = client.put("/api/shop", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {**payload, "slug": "freshbazaar"}
    assert client.get("/api/shop").json() == body

    # A full replace clears fields that are left out or empty.
    r = client.put("/api/shop", json={"name": "FreshBazaar"})
    assert r.status_code == 200
    assert r.json() == {**{k: "" for k in EMPTY_FIELDS}, **CHOICES, "name": "FreshBazaar", "slug": "freshbazaar"}


def test_text_is_trimmed_and_spaces_squashed(client):
    r = put_shop(
        client,
        name="  Fresh   Bazaar  ",
        tagline="  Fresh   everyday   deals ",
        logo="  https://cdn.example.com/logo.png  ",
        email="  hello@freshbazaar.com  ",
        address="  House 12\nRoad 5  ",
        hours="  9am   to   9pm ",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Fresh Bazaar"
    assert body["tagline"] == "Fresh everyday deals"
    assert body["hours"] == "9am to 9pm"
    assert body["logo"] == "https://cdn.example.com/logo.png"
    assert body["email"] == "hello@freshbazaar.com"
    # Address is trimmed at the ends but keeps its line breaks.
    assert body["address"] == "House 12\nRoad 5"


@pytest.mark.parametrize(
    "raw",
    [
        "+880 1712-345678",
        "8801712345678",
        "০১৭১২৩৪৫৬৭৮",
        "00880 1712 345678",
        "+8801712345678",
        "01712.345678",
        "(01712) 345678",
        "  01712-345678  ",
    ],
)
def test_phone_forms(client, raw):
    r = put_shop(client, phone=raw, whatsapp=raw)
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == "01712345678"
    assert r.json()["whatsapp"] == "01712345678"
    assert client.get("/api/shop").json()["phone"] == "01712345678"


def test_empty_phone_and_whatsapp_are_allowed(client):
    r = put_shop(client, phone="", whatsapp="   ")
    assert r.status_code == 200
    assert r.json()["phone"] == ""
    assert r.json()["whatsapp"] == ""


@pytest.mark.parametrize(
    "raw",
    ["12345", "0171234567", "017123456789", "02712345678", "0171234567a", "++8801712345678", "880"],
)
def test_bad_phone_is_rejected(client, raw):
    for field in ("phone", "whatsapp"):
        r = put_shop(client, **{field: raw})
        assert r.status_code == 422, (field, raw, r.text)
        messages = " ".join(str(e.get("msg", "")) for e in r.json()["detail"])
        assert "Write an 11-digit number, like 01712345678" in messages
    assert client.get("/api/shop").json()["phone"] == ""


@pytest.mark.parametrize("raw", ["not-an-email", "a@b", "a b@c.com", "@example.com", "name@example", "name@.com"])
def test_bad_email_is_rejected(client, raw):
    r = put_shop(client, email=raw)
    assert r.status_code == 422, (raw, r.text)
    messages = " ".join(str(e.get("msg", "")) for e in r.json()["detail"])
    assert "Write an email address like name@example.com" in messages


@pytest.mark.parametrize(
    "raw",
    ["javascript:alert(1)", "http://example.com/logo.png", "/upload/logo.png", "uploads/logo.png", "data:image/png;base64,abc"],
)
def test_bad_logo_is_rejected(client, raw):
    r = put_shop(client, logo=raw)
    assert r.status_code == 422, (raw, r.text)
    assert client.get("/api/shop").json()["logo"] == ""


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_blank_name_is_rejected(client, raw):
    r = client.put("/api/shop", json={"name": raw})
    assert r.status_code == 422, (raw, r.text)
    assert client.get("/api/shop").json()["name"] == "FreshBazaar"


def test_missing_name_is_rejected(client):
    r = client.put("/api/shop", json={"tagline": "No name"})
    assert r.status_code == 422
    assert client.get("/api/shop").json()["name"] == "FreshBazaar"


def test_unknown_language_and_bad_icon_are_rejected(client):
    assert put_shop(client, language="fr").status_code == 422
    assert put_shop(client, icon="javascript:alert(1)").status_code == 422


def test_slug_never_changes(client):
    r = put_shop(client, slug="hacked", name="New Name")
    assert r.status_code == 200, r.text
    assert r.json()["slug"] == "freshbazaar"
    assert r.json()["name"] == "New Name"
    assert client.get("/api/shop").json()["slug"] == "freshbazaar"


def test_missing_merchant_returns_404(client):
    client.app.dependency_overrides[get_merchant_id] = lambda: 999999
    try:
        r = client.get("/api/shop")
        assert r.status_code == 404
        assert r.json()["detail"] == "Shop not found"
        r = client.put("/api/shop", json={"name": "Nope"})
        assert r.status_code == 404
        assert r.json()["detail"] == "Shop not found"
    finally:
        client.app.dependency_overrides.pop(get_merchant_id, None)
