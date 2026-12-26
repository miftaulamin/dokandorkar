import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.error import URLError

import pytest
from sqlalchemy import text

from app import steadfast_rates
from app.db import SessionLocal, engine
from app.districts import DISTRICTS, lane_of, lanes_for
from app.models import CourierRate
from app.routers import delivery as delivery_router
from app.steadfast_rates import SteadfastUnavailable, fetch_rates

DEFAULTS = {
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

DHAKA_RATES = {"inside_dhaka": 70, "dhaka_to_sub": 90, "dhaka_to_outside": 130}
OTHER_RATES = {"same_district": 60, "to_dhaka": 100, "between_districts": 120}


@pytest.fixture(autouse=True)
def _clean_delivery():
    def _wipe():
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM courier_rates"))
            conn.execute(text("DELETE FROM delivery_settings"))

    _wipe()
    yield
    _wipe()


def fake_fetch(charges=None):
    calls = []
    table = charges or {}

    def _fetch(sender, weight_g):
        calls.append((sender, weight_g))
        if sender == "Dhaka City":
            return dict(table.get("Dhaka City", DHAKA_RATES))
        return dict(table.get(sender, OTHER_RATES))

    return _fetch, calls


def save(client, **fields):
    return client.put("/api/delivery", json={**DEFAULTS, **fields})


def seed_rates(sender, weight_g, charges, age_days=0):
    fetched_at = datetime.now(timezone.utc) - timedelta(days=age_days)
    with SessionLocal() as db:
        for lane, charge in charges.items():
            db.add(
                CourierRate(
                    courier="steadfast",
                    from_district=sender,
                    weight_g=weight_g,
                    lane=lane,
                    charge=charge,
                    fetched_at=fetched_at,
                )
            )
        db.commit()


def clear_rates():
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM courier_rates"))


# ===== districts =====


def test_district_list_and_order():
    names = list(DISTRICTS)
    assert len(names) == 65  # 64 districts, with Dhaka split into City and Sub-Urban
    assert names[0] == "Bagerhat" and DISTRICTS["Bagerhat"] == 66
    assert names[-1] == "Thakurgaon" and DISTRICTS["Thakurgaon"] == 46
    assert DISTRICTS["Dhaka City"] == 1
    assert DISTRICTS["Cox's Bazar"] == 42


def test_lanes_for_dhaka_city_and_others():
    assert lanes_for("Dhaka City") == ["inside_dhaka", "dhaka_to_sub", "dhaka_to_outside"]
    assert lane_of("Dhaka City", "Dhaka City") == "inside_dhaka"
    for name in ("Dhaka Sub-Urban", "Gazipur", "Narayanganj"):
        assert lane_of("Dhaka City", name) == "dhaka_to_sub"
    assert lane_of("Dhaka City", "Khulna") == "dhaka_to_outside"
    assert lane_of("Dhaka City", "Sylhet") == "dhaka_to_outside"

    assert lanes_for("Khulna") == ["same_district", "to_dhaka", "between_districts"]
    assert lane_of("Khulna", "Khulna") == "same_district"
    assert lane_of("Khulna", "Dhaka City") == "to_dhaka"
    assert lane_of("Khulna", "Sylhet") == "between_districts"
    assert lane_of("Khulna", "Nowhere") is None
    assert lanes_for("") == []


# ===== settings =====


def test_defaults(client):
    r = client.get("/api/delivery")
    assert r.status_code == 200
    body = r.json()
    assert body == {**DEFAULTS, "districts": list(DISTRICTS)}


def test_save_and_reread(client):
    payload = {
        "mode": "custom",
        "from_district": "Dhaka City",
        "weight_g": 1000,
        "same_fee": 50,
        "other_fee": 100,
        "special": [{"district": "Sylhet", "fee": 90}],
        "fixes": {
            "inside_dhaka": 65,
            "dhaka_to_sub": 85,
            "dhaka_to_outside": 125,
            "to_dhaka": 999,
            "nonsense": 1,
        },
        "free_over": 2000,
        "same_days": "1-2 days",
        "other_days": "3-5 days",
    }
    r = client.put("/api/delivery", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {
        **payload,
        "fixes": {"inside_dhaka": 65, "dhaka_to_sub": 85, "dhaka_to_outside": 125},
        "districts": list(DISTRICTS),
    }
    assert client.get("/api/delivery").json() == body

    # A full replace resets left-out fields to defaults.
    r = client.put("/api/delivery", json={"from_district": "Khulna"})
    assert r.status_code == 200, r.text
    assert r.json() == {
        **DEFAULTS,
        "from_district": "Khulna",
        "districts": list(DISTRICTS),
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"from_district": "Atlantis"},
        {"weight_g": 1500},
        {"weight_g": 0},
        {"same_fee": -1},
        {"same_fee": 10001},
        {"other_fee": -1},
        {"other_fee": 10001},
        {"free_over": -1},
        {"free_over": 1000001},
        {"special": [{"district": "Sylhet", "fee": -1}]},
        {"special": [{"district": "Sylhet", "fee": 10001}]},
        {"special": [{"district": "Atlantis", "fee": 50}]},
        {"from_district": "Dhaka City", "fixes": {"inside_dhaka": -1}},
        {"from_district": "Dhaka City", "fixes": {"inside_dhaka": 10001}},
        {"same_days": "x" * 41},
        {"other_days": "x" * 41},
        {"mode": "other"},
        {"mode": "steadfast"},
        {"mode": "steadfast", "from_district": "Khulna"},
    ],
)
def test_bad_settings_are_rejected(client, fields):
    r = save(client, **fields)
    assert r.status_code == 422, (fields, r.text)
    assert client.get("/api/delivery").json()["mode"] == "custom"


def test_steadfast_without_rates_has_message(client):
    r = save(client, mode="steadfast", from_district="Khulna")
    assert r.status_code == 422
    assert r.json()["detail"] == "Get the Steadfast prices first"


def test_special_rules(client):
    r = save(client, special=[{"district": "Sylhet", "fee": 50}, {"district": "Sylhet", "fee": 60}])
    assert r.status_code == 422

    r = save(client, from_district="Khulna", special=[{"district": "Khulna", "fee": 50}])
    assert r.status_code == 422
    assert "Your own district already has a price" in " ".join(
        str(e.get("msg", "")) for e in r.json()["detail"]
    )

    # 64 distinct districts is allowed, 65 is not.
    others = [name for name in DISTRICTS if name != "Khulna"]
    assert len(others) == 64
    r = save(client, from_district="Khulna", special=[{"district": n, "fee": 10} for n in others])
    assert r.status_code == 200, r.text
    too_many = others + ["Khulna"]
    r = save(client, special=[{"district": n, "fee": 10} for n in too_many])
    assert r.status_code == 422


def test_switching_modes_keeps_both_sets(client, monkeypatch):
    fetch, calls = fake_fetch()
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch)

    r = save(
        client,
        mode="custom",
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
        fixes={"to_dhaka": 105},
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500}).status_code == 200

    r = save(
        client,
        mode="steadfast",
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
        fixes={"to_dhaka": 105},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "steadfast"
    assert body["special"] == [{"district": "Sylhet", "fee": 95}]
    assert body["fixes"] == {"to_dhaka": 105}

    r = save(
        client,
        mode="custom",
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
        fixes={"to_dhaka": 105},
    )
    assert r.status_code == 200
    assert r.json()["special"] == [{"district": "Sylhet", "fee": 95}]
    assert r.json()["fixes"] == {"to_dhaka": 105}


# ===== steadfast rates endpoint =====


def test_steadfast_fetch_and_cache_within_7_days(client, monkeypatch):
    fetch, calls = fake_fetch()
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch)

    r = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["from_district"] == "Khulna"
    assert body["weight_g"] == 500
    assert body["stale"] is False
    assert [x["lane"] for x in body["rates"]] == ["same_district", "to_dhaka", "between_districts"]
    assert [x["charge"] for x in body["rates"]] == [60, 100, 120]
    assert body["rates"][0]["districts"] == ["Khulna"]
    assert body["rates"][1]["districts"] == ["Dhaka City"]
    assert "Sylhet" in body["rates"][2]["districts"]
    assert "Khulna" not in body["rates"][2]["districts"]
    assert len(calls) == 1

    # Saved rates younger than 7 days are used without asking Steadfast again.
    r2 = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500})
    assert r2.status_code == 200
    assert len(calls) == 1
    assert r2.json()["rates"] == body["rates"]
    assert r2.json()["stale"] is False


def test_steadfast_dhaka_city_groups(client, monkeypatch):
    fetch, calls = fake_fetch()
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch)

    r = client.get("/api/delivery/steadfast", params={"from_district": "Dhaka City", "weight_g": 2000})
    assert r.status_code == 200, r.text
    body = r.json()
    assert calls == [("Dhaka City", 2000)]
    assert [x["lane"] for x in body["rates"]] == ["inside_dhaka", "dhaka_to_sub", "dhaka_to_outside"]
    assert [x["charge"] for x in body["rates"]] == [70, 90, 130]
    assert body["rates"][0]["districts"] == ["Dhaka City"]
    assert body["rates"][1]["districts"] == ["Dhaka Sub-Urban", "Gazipur", "Narayanganj"]
    assert "Khulna" in body["rates"][2]["districts"]
    assert "Dhaka City" not in body["rates"][2]["districts"]


def test_steadfast_refresh_true_fetches_again(client, monkeypatch):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120}, age_days=1)
    new_rates = {"same_district": 61, "to_dhaka": 101, "between_districts": 121}
    fetch2, calls2 = fake_fetch({"Khulna": new_rates})
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch2)

    r = client.get(
        "/api/delivery/steadfast",
        params={"from_district": "Khulna", "weight_g": 500, "refresh": "true"},
    )
    assert r.status_code == 200, r.text
    assert len(calls2) == 1
    assert [x["charge"] for x in r.json()["rates"]] == [61, 101, 121]
    assert r.json()["stale"] is False

    # New prices replaced the saved ones, so a normal read sees them.
    monkeypatch.setattr(delivery_router, "fetch_rates", lambda s, w: (_ for _ in ()).throw(AssertionError("should not fetch")))
    r = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500})
    assert [x["charge"] for x in r.json()["rates"]] == [61, 101, 121]


def test_steadfast_stale_fallback_when_older_than_7_days(client, monkeypatch):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120}, age_days=8)
    fetch, calls = fake_fetch()
    fetch = lambda s, w: (_ for _ in ()).throw(SteadfastUnavailable("down"))
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch)

    r = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stale"] is True
    assert [x["charge"] for x in body["rates"]] == [60, 100, 120]
    assert body["rates"][0]["districts"] == ["Khulna"]


def test_steadfast_refresh_asks_at_most_once_a_minute(client, monkeypatch):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120})
    fetch, calls = fake_fetch()
    monkeypatch.setattr(delivery_router, "fetch_rates", fetch)
    r = client.get(
        "/api/delivery/steadfast",
        params={"from_district": "Khulna", "weight_g": 500, "refresh": "true"},
    )
    assert r.status_code == 200
    assert calls == [] and r.json()["stale"] is False


def test_steadfast_refresh_failure_returns_stale_saved(client, monkeypatch):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120}, age_days=1)
    monkeypatch.setattr(
        delivery_router, "fetch_rates", lambda s, w: (_ for _ in ()).throw(SteadfastUnavailable("down"))
    )
    r = client.get(
        "/api/delivery/steadfast",
        params={"from_district": "Khulna", "weight_g": 500, "refresh": "true"},
    )
    assert r.status_code == 200
    assert r.json()["stale"] is True


def test_steadfast_unavailable_with_no_saved_is_503(client, monkeypatch):
    monkeypatch.setattr(
        delivery_router, "fetch_rates", lambda s, w: (_ for _ in ()).throw(SteadfastUnavailable("down"))
    )
    r = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 500})
    assert r.status_code == 503
    assert r.json()["detail"] == (
        "Steadfast did not answer. Try again in a minute, or use your own prices."
    )


def test_steadfast_unknown_district_and_weight(client, monkeypatch):
    monkeypatch.setattr(
        delivery_router, "fetch_rates", lambda s, w: (_ for _ in ()).throw(AssertionError("no fetch"))
    )
    r = client.get("/api/delivery/steadfast", params={"from_district": "Nowhere", "weight_g": 500})
    assert r.status_code == 422
    r = client.get("/api/delivery/steadfast", params={"from_district": "Khulna", "weight_g": 1500})
    assert r.status_code == 422


# ===== quote =====


def test_quote_custom_mode(client, monkeypatch):
    save(
        client,
        mode="custom",
        from_district="Khulna",
        same_fee=60,
        other_fee=120,
        special=[{"district": "Sylhet", "fee": 90}],
        same_days="1-2 days",
        other_days="3-5 days",
    )

    def q(district, subtotal=500):
        r = client.get("/api/delivery/quote", params={"district": district, "subtotal": subtotal})
        assert r.status_code == 200, r.text
        return r.json()

    assert q("Khulna") == {
        "fee": 60,
        "normal_fee": 60,
        "free": False,
        "days": "1-2 days",
        "mode": "custom",
        "courier_cost": None,
    }
    assert q("Sylhet") == {
        "fee": 90,
        "normal_fee": 90,
        "free": False,
        "days": "3-5 days",
        "mode": "custom",
        "courier_cost": None,
    }
    assert q("Dhaka City") == {
        "fee": 120,
        "normal_fee": 120,
        "free": False,
        "days": "3-5 days",
        "mode": "custom",
        "courier_cost": None,
    }

    # With saved Steadfast rates the custom fee stays the same, but courier cost shows.
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120})
    assert q("Dhaka City")["fee"] == 120
    assert q("Dhaka City")["courier_cost"] == 100
    assert q("Khulna")["courier_cost"] == 60
    assert q("Sylhet")["courier_cost"] == 120


def test_quote_steadfast_mode_rates_and_fixes(client, monkeypatch):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120})
    r = save(
        client,
        mode="steadfast",
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
        fixes={"between_districts": 110},
        same_days="same",
        other_days="other",
    )
    assert r.status_code == 200, r.text

    def q(district, subtotal=500):
        r = client.get("/api/delivery/quote", params={"district": district, "subtotal": subtotal})
        assert r.status_code == 200, r.text
        return r.json()

    # Fix wins over the saved rate, for both the customer fee and courier cost.
    assert q("Sylhet") == {
        "fee": 110,
        "normal_fee": 110,
        "free": False,
        "days": "other",
        "mode": "steadfast",
        "courier_cost": 110,
    }
    assert q("Dhaka City")["fee"] == 100
    assert q("Dhaka City")["courier_cost"] == 100
    assert q("Khulna")["fee"] == 60
    assert q("Khulna")["courier_cost"] == 60
    assert q("Khulna")["days"] == "same"


def test_quote_fallback_without_rates(client):
    seed_rates("Khulna", 500, {"same_district": 60, "to_dhaka": 100, "between_districts": 120})
    r = save(
        client,
        mode="steadfast",
        from_district="Khulna",
        same_fee=55,
        other_fee=115,
        special=[{"district": "Sylhet", "fee": 95}],
    )
    assert r.status_code == 200, r.text
    clear_rates()

    def q(district):
        r = client.get("/api/delivery/quote", params={"district": district, "subtotal": 500})
        assert r.status_code == 200, r.text
        return r.json()

    # No saved rate -> custom price, and courier cost is unknown.
    assert q("Khulna") == {
        "fee": 55,
        "normal_fee": 55,
        "free": False,
        "days": "",
        "mode": "steadfast",
        "courier_cost": None,
    }
    assert q("Dhaka City")["fee"] == 115
    assert q("Dhaka City")["courier_cost"] is None
    assert q("Sylhet")["fee"] == 95


def test_quote_free_delivery_exactly_at_limit(client):
    save(client, from_district="Khulna", same_fee=60, other_fee=120, free_over=1000)

    def q(subtotal):
        r = client.get("/api/delivery/quote", params={"district": "Dhaka City", "subtotal": subtotal})
        assert r.status_code == 200, r.text
        return r.json()

    below = q(999)
    assert below["free"] is False and below["fee"] == 120 and below["normal_fee"] == 120
    at = q(1000)
    assert at["free"] is True and at["fee"] == 0 and at["normal_fee"] == 120
    above = q(1500)
    assert above["free"] is True and above["fee"] == 0

    # free_over = 0 turns free delivery off.
    save(client, from_district="Khulna", same_fee=60, other_fee=120, free_over=0)
    off = q(100000)
    assert off["free"] is False and off["fee"] == 120


def test_quote_unknown_district_is_422(client):
    r = client.get("/api/delivery/quote", params={"district": "Nowhere", "subtotal": 500})
    assert r.status_code == 422
    r = client.get("/api/delivery/quote", params={"district": "Khulna", "subtotal": -1})
    assert r.status_code == 422


def test_quote_never_includes_one_percent_fee(client):
    seed_rates("Khulna", 500, {"same_district": 200, "to_dhaka": 200, "between_districts": 200})
    save(client, mode="steadfast", from_district="Khulna", same_fee=200, other_fee=200, free_over=0)
    r = client.get("/api/delivery/quote", params={"district": "Dhaka City", "subtotal": 500})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"fee", "normal_fee", "free", "days", "mode", "courier_cost"}
    assert body["courier_cost"] == 200
    assert body["normal_fee"] == 200
    assert body["fee"] == 200
    assert 202 not in body.values()
    assert not any("percent" in key or "fee_1" in key for key in body)


# ===== fetch_rates itself =====


class FakeResponse:
    def __init__(self, payload, raw=None):
        self.payload = payload
        self.raw = raw

    def read(self):
        if self.raw is not None:
            return self.raw
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def ok_payload(qs):
    from_id = int(qs["from"][0])
    to_id = int(qs["to"][0])
    if from_id == 1:
        table = {1: ("inside_dhaka", 70), 14: ("dhaka_to_sub", 90), 3: ("dhaka_to_outside", 130)}
        lane, charge = table[to_id]
    elif to_id == from_id:
        lane, charge = "same_district", 60
    elif to_id == 1:
        lane, charge = "to_dhaka", 100
    else:
        lane, charge = "between_districts", 120
    return {"available": True, "charge": charge, "lane": lane}


def install_urlopen(monkeypatch, handler):
    calls = []

    def fake_urlopen(request, timeout=None):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
        calls.append((request, qs, timeout))
        result = handler(qs, len(calls))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(steadfast_rates.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_fetch_rates_three_requests(monkeypatch):
    calls = install_urlopen(monkeypatch, lambda qs, n: FakeResponse(ok_payload(qs)))
    rates = fetch_rates("Khulna", 500)
    assert rates == {"same_district": 60, "to_dhaka": 100, "between_districts": 120}
    assert len(calls) == 3
    for request, qs, timeout in calls:
        assert timeout == 5
        assert request.full_url.startswith("https://steadfast.com.bd/pricing/quote?")
        assert request.get_header("User-agent") == "Mozilla/5.0"
        assert request.get_header("Accept") == "application/json"
        assert qs["from"] == ["6"]
        assert qs["category"] == ["1"]
        assert qs["weight"] == ["0.5"]
        assert qs["service"] == ["1"]
        assert qs["delivery"] == ["0"]
    assert [c[1]["to"][0] for c in calls] == ["6", "1", "3"]


def test_fetch_rates_dhaka_city_and_sylhet_targets(monkeypatch):
    calls = install_urlopen(monkeypatch, lambda qs, n: FakeResponse(ok_payload(qs)))
    rates = fetch_rates("Dhaka City", 1000)
    assert rates == {"inside_dhaka": 70, "dhaka_to_sub": 90, "dhaka_to_outside": 130}
    assert [c[1]["to"][0] for c in calls] == ["1", "14", "3"]
    assert calls[0][1]["weight"] == ["1"]

    calls.clear()
    rates = fetch_rates("Sylhet", 2000)
    assert rates == {"same_district": 60, "to_dhaka": 100, "between_districts": 120}
    assert [c[1]["to"][0] for c in calls] == ["3", "1", "6"]
    assert calls[0][1]["weight"] == ["2"]


def test_fetch_rates_retries_once_then_succeeds(monkeypatch):
    def handler(qs, n):
        if n == 1:
            return URLError("blip")
        return FakeResponse(ok_payload(qs))

    calls = install_urlopen(monkeypatch, handler)
    rates = fetch_rates("Khulna", 500)
    assert rates == {"same_district": 60, "to_dhaka": 100, "between_districts": 120}
    assert len(calls) == 4


def test_fetch_rates_gives_up_after_two_tries(monkeypatch):
    calls = install_urlopen(monkeypatch, lambda qs, n: URLError("down"))
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)
    assert len(calls) == 2


def test_fetch_rates_all_three_or_nothing(monkeypatch):
    def handler(qs, n):
        if qs["to"][0] == "3":
            return URLError("last one down")
        return FakeResponse(ok_payload(qs))

    calls = install_urlopen(monkeypatch, handler)
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)
    assert len(calls) == 4  # first target once, second once, third twice


def test_fetch_rates_wrong_lane_is_rejected(monkeypatch):
    def handler(qs, n):
        payload = ok_payload(qs)
        if qs["to"][0] == "6":
            payload["lane"] = "to_dhaka"
        return FakeResponse(payload)

    calls = install_urlopen(monkeypatch, handler)
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)
    assert len(calls) == 2


def test_fetch_rates_unavailable_is_rejected(monkeypatch):
    def handler(qs, n):
        return FakeResponse({**ok_payload(qs), "available": False})

    install_urlopen(monkeypatch, handler)
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)


def test_fetch_rates_bad_json_is_rejected(monkeypatch):
    install_urlopen(monkeypatch, lambda qs, n: FakeResponse(None, raw=b"<html>oops</html>"))
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)


@pytest.mark.parametrize("bad_charge", [0, -5, 10001, "70", 70.5, True, None])
def test_fetch_rates_bad_charge_is_rejected(monkeypatch, bad_charge):
    def handler(qs, n):
        return FakeResponse({**ok_payload(qs), "charge": bad_charge})

    install_urlopen(monkeypatch, handler)
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Khulna", 500)


def test_fetch_rates_unknown_sender(monkeypatch):
    calls = install_urlopen(monkeypatch, lambda qs, n: FakeResponse(ok_payload(qs)))
    with pytest.raises(SteadfastUnavailable):
        fetch_rates("Nowhere", 500)
    assert calls == []
