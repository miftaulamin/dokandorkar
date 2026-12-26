import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from app.db import SessionLocal
from app.main import app
from app.models import (
    LoginFailure,
    Merchant,
    PasswordLink,
    ShopMember,
    User,
    UserSession,
)
from app.routers import auth as auth_module
from app.security import hash_token, new_token, verify_password

API_DIR = Path(__file__).resolve().parent.parent

LOGIN_TAKEN = "This mobile number or email already has an account. Log in instead."
LOGIN_WRONG = "The mobile number, email or password is wrong"
TOO_MANY = "Too many tries. Wait 15 minutes and try again."
LINK_EXPIRED = "This link has expired. Ask for a new one."
WRONG_CURRENT = "Your current password is wrong"


def signup(client, **overrides):
    data = {
        "name": "Rahim Uddin",
        "login": "01712345678",
        "password": "secret123",
        "shop_name": "Fresh Shop",
        "business_type": "",
    }
    data.update(overrides)
    return client.post("/api/auth/signup", json=data)


def do_login(client, login_value, password="secret123", headers=None):
    return client.post(
        "/api/auth/login", json={"login": login_value, "password": password}, headers=headers
    )


def shop_header(shop_id):
    return {"X-Shop-Id": str(shop_id)}


def assert_no_store(r):
    assert r.headers.get("cache-control") == "no-store", r.headers


def assert_cookie_flags(r, secure=False):
    cookie = r.headers.get("set-cookie")
    assert cookie, r.headers
    low = cookie.lower()
    assert "dk_session=" in cookie
    assert "httponly" in low
    assert "samesite=lax" in low
    assert "path=/" in low
    assert "max-age=2592000" in low
    if secure:
        assert "; secure" in low
    else:
        assert "secure" not in low


def error_text(r):
    return " ".join(str(e.get("msg", "")) for e in r.json().get("detail", []))


def me_body(client):
    return client.get("/api/auth/me").json()


def add_link(user_id, token, delta=timedelta(hours=24)):
    with SessionLocal() as db:
        db.add(
            PasswordLink(
                token_hash=hash_token(token),
                user_id=user_id,
                expires_at=datetime.now(timezone.utc) + delta,
            )
        )
        db.commit()


def add_failure(login_value, ip, minutes_ago=1):
    with SessionLocal() as db:
        db.add(
            LoginFailure(
                login=login_value,
                ip=ip,
                created_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago),
            )
        )
        db.commit()


def order_payload(product_id, price, district="Dhaka City"):
    return {
        "request_key": "00000000-0000-4000-8000-000000000001",
        "name": "Nusrat Jahan",
        "phone": "01712345678",
        "email": "",
        "district": district,
        "address": "House 12, Road 5, Dhanmondi",
        "note": "",
        "items": [{"product_id": product_id, "option": "", "qty": 1}],
        "expected_total": price,
    }


# ===== signup and me =====


def test_signup_me_cookie_and_storage(anon_client):
    r = signup(
        anon_client,
        name="  Rahim   Uddin ",
        login="01712345678",
        shop_name="  Fresh   Shop  ",
        business_type="  Beauty   and cosmetics ",
    )
    assert r.status_code == 201, r.text
    assert_no_store(r)
    body = r.json()
    assert set(body) == {"user", "shops"}
    assert set(body["user"]) == {"id", "name", "login"}
    assert set(body["shops"][0]) == {"id", "name", "slug", "logo"}
    assert body["user"]["name"] == "Rahim Uddin"
    assert body["user"]["login"] == "01712345678"
    assert body["shops"][0]["name"] == "Fresh Shop"
    assert body["shops"][0]["slug"] == "fresh-shop"
    assert body["shops"][0]["logo"] == ""
    assert body["shops"][0]["id"] != 1
    for secret in ("scrypt$", "secret123", "password"):
        assert secret not in r.text
    assert_cookie_flags(r)

    token = anon_client.cookies.get("dk_session")
    assert token
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.phone == "01712345678"))
        assert user is not None and user.email is None
        assert user.password_hash.startswith("scrypt$32768$8$1$")
        assert user.password_hash != "secret123"
        assert verify_password("secret123", user.password_hash) is True
        assert verify_password("wrong", user.password_hash) is False
        assert verify_password("", "") is False
        assert verify_password("x", "garbage") is False
        assert verify_password("x", "scrypt$bad$1$1$aa$bb") is False
        shop = db.get(Merchant, body["shops"][0]["id"])
        assert shop.business_type == "Beauty and cosmetics"
        member = db.scalar(
            select(ShopMember).where(
                ShopMember.user_id == user.id, ShopMember.merchant_id == shop.id
            )
        )
        assert member is not None and member.role == "owner"
        session = db.scalar(select(UserSession).where(UserSession.user_id == user.id))
        assert session is not None
        assert session.token_hash == hash_token(token)
        assert session.token_hash != token
        assert len(session.token_hash) == 64

    r_me = anon_client.get("/api/auth/me")
    assert r_me.status_code == 200
    assert_no_store(r_me)
    assert r_me.json() == body

    anon_client.cookies.clear()
    r_anon = anon_client.get("/api/auth/me")
    assert r_anon.status_code == 401
    assert r_anon.json()["detail"] == "Please log in"
    assert_no_store(r_anon)


def test_signup_validation_and_taken_login(anon_client):
    for password in ("x" * 7, "x" * 129):
        r = signup(anon_client, password=password)
        assert r.status_code == 422
    for value in ("", "   "):
        assert signup(anon_client, name=value).status_code == 422
        assert signup(anon_client, shop_name=value).status_code == 422
    r = signup(anon_client, shop_name="   ")
    assert "Write your shop name" in error_text(r)
    assert signup(anon_client, shop_name="x" * 121).status_code == 422
    assert signup(anon_client, business_type="x" * 41).status_code == 422
    assert signup(anon_client, name="x" * 121).status_code == 422
    assert anon_client.post("/api/auth/signup", json={"name": "A"}).status_code == 422

    for bad in ("abc", "12345", "a@b", "@", "  ", "name@example", "01712345678a", "01712345678@"):
        r = signup(anon_client, login=bad)
        assert r.status_code == 422, (bad, r.text)
        assert "Write a mobile number or email" in error_text(r), (bad, r.text)
    r = do_login(anon_client, "not-a-login", "secret123")
    assert r.status_code == 422
    assert "Write a mobile number or email" in error_text(r)

    ok = signup(anon_client, password="  abcd  ")
    assert ok.status_code == 201, ok.text
    assert ok.json()["user"]["login"] == "01712345678"
    taken = signup(anon_client, login="+8801712345678", password="another123")
    assert taken.status_code == 409
    assert taken.json()["detail"] == LOGIN_TAKEN
    assert_no_store(taken)
    taken2 = signup(anon_client, login="০১৭১২৩৪৫৬৭৮", password="another123")
    assert taken2.status_code == 409
    assert taken2.json()["detail"] == LOGIN_TAKEN

    # Password is stored and checked exactly, not trimmed.
    anon_client.cookies.clear()
    assert do_login(anon_client, "01712345678", "abcd").status_code == 401
    assert do_login(anon_client, "01712345678", "  abcd  ").status_code == 200


def test_email_login_lowercase_and_phone_forms(anon_client):
    r = signup(anon_client, login=" Owner@Example.COM ")
    assert r.status_code == 201, r.text
    assert r.json()["user"]["login"] == "owner@example.com"
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        assert user is not None and user.phone is None
    taken = signup(anon_client, login="OWNER@example.com")
    assert taken.status_code == 409
    assert taken.json()["detail"] == LOGIN_TAKEN

    anon_client.cookies.clear()
    assert do_login(anon_client, " OWNER@Example.com ", "secret123").status_code == 200
    assert do_login(anon_client, "owner@example.com", "wrongpass").status_code == 401
    assert do_login(anon_client, "nobody@example.com", "secret123").status_code == 401

    # Phone account logs in through every written form, and each login is a new session.
    r = signup(anon_client, login="01712345678")
    assert r.status_code == 201, r.text
    account_id = r.json()["user"]["id"]
    anon_client.cookies.clear()
    for form in ("01712345678", "+880 1712-345678", "8801712345678", "০১৭১২৩৪৫৬৭৮", "00880 1712 345678"):
        ok = do_login(anon_client, form, "secret123")
        assert ok.status_code == 200, (form, ok.text)
        assert_no_store(ok)
        assert ok.json()["user"]["id"] == account_id
    with SessionLocal() as db:
        sessions = db.scalars(select(UserSession).where(UserSession.user_id == account_id)).all()
        assert len(sessions) == 6
        assert len({s.token_hash for s in sessions}) == 6


def test_login_failure_text_and_empty_or_bad_hash(anon_client):
    r = signup(anon_client, login="owner@example.com")
    assert r.status_code == 201
    anon_client.cookies.clear()
    wrong = do_login(anon_client, "owner@example.com", "wrongpass")
    unknown = do_login(anon_client, "nobody@example.com", "secret123")
    assert wrong.status_code == 401 and unknown.status_code == 401
    assert wrong.json()["detail"] == LOGIN_WRONG
    assert unknown.json()["detail"] == LOGIN_WRONG
    assert_no_store(wrong)

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        user.password_hash = ""
        db.commit()
    empty = do_login(anon_client, "owner@example.com", "")
    assert empty.status_code == 401 and empty.json()["detail"] == LOGIN_WRONG

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        user.password_hash = "garbage"
        db.commit()
    bad = do_login(anon_client, "owner@example.com", "secret123")
    assert bad.status_code == 401 and bad.json()["detail"] == LOGIN_WRONG


def test_cookie_secure_flag_and_logout(anon_client, monkeypatch):
    monkeypatch.setattr(auth_module.settings, "app_env", "development")
    r = signup(anon_client)
    assert r.status_code == 201
    assert_cookie_flags(r, secure=False)
    token = anon_client.cookies.get("dk_session")

    monkeypatch.setattr(auth_module.settings, "app_env", "production")
    r2 = do_login(anon_client, "01712345678")
    assert r2.status_code == 200
    assert_cookie_flags(r2, secure=True)
    monkeypatch.setattr(auth_module.settings, "app_env", "development")

    # Logout deletes the session row, clears the cookie, and works without a cookie.
    anon_client.cookies.clear()
    anon_client.cookies.set("dk_session", token)
    r_out = anon_client.post("/api/auth/logout")
    assert r_out.status_code == 204
    assert_no_store(r_out)
    cookie = (r_out.headers.get("set-cookie") or "").lower()
    assert "dk_session=" in cookie
    assert "max-age=0" in cookie
    with SessionLocal() as db:
        assert db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token))) is None
    anon_client.cookies.clear()
    assert anon_client.get("/api/auth/me").status_code == 401
    assert anon_client.post("/api/auth/logout").status_code == 204


def test_session_expiry_and_cleanup_on_login(anon_client):
    r = signup(anon_client)
    assert r.status_code == 201
    user_id = r.json()["user"]["id"]
    old_token = anon_client.cookies.get("dk_session")
    with SessionLocal() as db:
        session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(old_token)))
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    anon_client.cookies.clear()
    expired = anon_client.get(
        "/api/auth/me", headers={"Cookie": f"dk_session={old_token}"}
    )
    assert expired.status_code == 401
    assert expired.json()["detail"] == "Please log in"

    fresh = do_login(anon_client, "01712345678")
    assert fresh.status_code == 200
    new_token_value = anon_client.cookies.get("dk_session")
    assert new_token_value and new_token_value != old_token
    with SessionLocal() as db:
        rows = db.scalars(select(UserSession).where(UserSession.user_id == user_id)).all()
        assert len(rows) == 1
        assert rows[0].token_hash == hash_token(new_token_value)

    # A valid older session is not removed just because a new login happens.
    other_token = new_token()
    with SessionLocal() as db:
        db.add(
            UserSession(
                token_hash=hash_token(other_token),
                user_id=user_id,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            )
        )
        db.commit()
    assert do_login(anon_client, "01712345678").status_code == 200
    with SessionLocal() as db:
        rows = db.scalars(select(UserSession).where(UserSession.user_id == user_id)).all()
        assert len(rows) == 3

    anon_client.cookies.clear()
    tampered = anon_client.get(
        "/api/auth/me", headers={"Cookie": "dk_session=tampered-token"}
    )
    assert tampered.status_code == 401


# ===== throttling =====


def test_login_throttle_per_login_and_ip(anon_client):
    assert signup(anon_client).status_code == 201
    anon_client.cookies.clear()
    for _ in range(5):
        r = do_login(anon_client, "01712345678", "wrongpass")
        assert r.status_code == 401
        assert r.json()["detail"] == LOGIN_WRONG
    with SessionLocal() as db:
        failures = db.scalars(select(LoginFailure)).all()
        assert len(failures) == 5
        assert {f.login for f in failures} == {"01712345678"}
        assert {f.ip for f in failures} == {"testclient"}
    blocked = do_login(anon_client, "01712345678", "secret123")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == TOO_MANY
    assert_no_store(blocked)
    # Canonical form counts against the same login.
    blocked2 = do_login(anon_client, "+8801712345678", "secret123")
    assert blocked2.status_code == 429

    # Forwarded headers are not trusted: the 5th failure is stored under the client IP.
    with SessionLocal() as db:
        for row in db.scalars(select(LoginFailure)):
            db.delete(row)
        db.commit()
    for _ in range(4):
        assert do_login(anon_client, "01712345678", "wrongpass").status_code == 401
    fifth = do_login(
        anon_client, "01712345678", "wrongpass", headers={"X-Forwarded-For": "10.9.9.9"}
    )
    assert fifth.status_code == 401
    with SessionLocal() as db:
        ip = db.scalar(select(LoginFailure.ip).limit(1))
        assert ip == "testclient"
        assert db.scalar(select(LoginFailure).where(LoginFailure.ip == "10.9.9.9")) is None


def test_login_throttle_global_window_cleanup_and_success_reset(anon_client):
    assert signup(anon_client).status_code == 201
    anon_client.cookies.clear()

    # 5 failures on another IP do not block this IP (total under 50).
    add_failure("01712345678", "testclient")
    add_failure("01712345678", "testclient")
    for _ in range(5):
        add_failure("01712345678", "10.0.0.1")
    ok = do_login(anon_client, "01712345678", "secret123")
    assert ok.status_code == 200
    with SessionLocal() as db:
        # Only this (login, ip)'s failures are deleted.
        assert db.scalars(
            select(LoginFailure).where(LoginFailure.ip == "testclient")
        ).all() == []
        remaining = db.scalars(select(LoginFailure)).all()
        assert len(remaining) == 5
        assert {row.ip for row in remaining} == {"10.0.0.1"}
        for row in db.scalars(select(LoginFailure)):
            db.delete(row)
        db.commit()

    # Old failures (over 15 minutes) do not count.
    for _ in range(5):
        add_failure("01712345678", "testclient", minutes_ago=16)
    assert do_login(anon_client, "01712345678", "secret123").status_code == 200
    with SessionLocal() as db:
        for row in db.scalars(select(LoginFailure)):
            db.delete(row)
        db.commit()

    # 50 failures across IPs block the login for everyone.
    for i in range(50):
        add_failure("01712345678", f"10.1.0.{i}")
    blocked = do_login(anon_client, "01712345678", "secret123")
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == TOO_MANY

    # Rows older than a day are deleted while handling an attempt.
    with SessionLocal() as db:
        for row in db.scalars(select(LoginFailure)):
            db.delete(row)
        db.commit()
    add_failure("01712345678", "testclient", minutes_ago=24 * 60 + 5)
    assert do_login(anon_client, "01712345678", "wrongpass").status_code == 401
    with SessionLocal() as db:
        rows = db.scalars(select(LoginFailure)).all()
        assert len(rows) == 1
        assert (datetime.now(timezone.utc) - rows[0].created_at).total_seconds() < 60


# ===== changing password =====


def test_change_password_sessions_and_errors(anon_client, monkeypatch):
    monkeypatch.setattr(auth_module.settings, "app_env", "development")
    r = signup(anon_client)
    assert r.status_code == 201, r.text
    user_id = r.json()["user"]["id"]

    from fastapi.testclient import TestClient

    with TestClient(app) as second:
        assert do_login(second, "01712345678").status_code == 200
        assert second.get("/api/auth/me").status_code == 200

        bad = anon_client.post(
            "/api/auth/password", json={"current": "wrong", "password": "newsecret1"}
        )
        assert bad.status_code == 400
        assert bad.json()["detail"] == WRONG_CURRENT
        assert do_login(anon_client, "01712345678", "secret123").status_code == 200

        for bad_password in ("x" * 7, "x" * 129):
            r = anon_client.post(
                "/api/auth/password",
                json={"current": "secret123", "password": bad_password},
            )
            assert r.status_code == 422

        ok = anon_client.post(
            "/api/auth/password", json={"current": "secret123", "password": "newsecret1"}
        )
        assert ok.status_code == 204
        assert_no_store(ok)
        assert anon_client.get("/api/auth/me").status_code == 200
        assert second.get("/api/auth/me").status_code == 401

        anon_client.cookies.clear()
        assert do_login(anon_client, "01712345678", "secret123").status_code == 401
        assert do_login(anon_client, "01712345678", "newsecret1").status_code == 200
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert verify_password("newsecret1", user.password_hash) is True
            assert "newsecret1" not in user.password_hash

    # Password is not trimmed.
    r = anon_client.post(
        "/api/auth/password", json={"current": "newsecret1", "password": "  spaced pass  "}
    )
    assert r.status_code == 204
    anon_client.cookies.clear()
    assert do_login(anon_client, "01712345678", "newsecret1").status_code == 401
    assert do_login(anon_client, "01712345678", "spaced pass").status_code == 401
    assert do_login(anon_client, "01712345678", "  spaced pass  ").status_code == 200

    anon_client.cookies.clear()
    r = anon_client.post("/api/auth/password", json={"current": "x", "password": "newsecret2"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Please log in"


def test_change_password_is_throttled_and_success_clears_failures(anon_client):
    assert signup(anon_client).status_code == 201
    for _ in range(5):
        r = anon_client.post(
            "/api/auth/password", json={"current": "wrong", "password": "newsecret1"}
        )
        assert r.status_code == 400
        assert r.json()["detail"] == WRONG_CURRENT
    blocked = anon_client.post(
        "/api/auth/password", json={"current": "secret123", "password": "newsecret1"}
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == TOO_MANY

    with SessionLocal() as db:
        for row in db.scalars(select(LoginFailure)):
            db.delete(row)
        db.commit()
    add_failure("01712345678", "testclient")
    add_failure("01712345678", "testclient")
    add_failure("01712345678", "10.0.0.9")
    ok = anon_client.post(
        "/api/auth/password", json={"current": "secret123", "password": "newsecret1"}
    )
    assert ok.status_code == 204
    with SessionLocal() as db:
        rows = db.scalars(select(LoginFailure)).all()
        assert len(rows) == 1
        assert rows[0].ip == "10.0.0.9"


# ===== password links =====


def test_password_link_get_set_single_use_and_sessions(anon_client):
    r = signup(anon_client, name="Owner Name", login="owner@example.com")
    assert r.status_code == 201, r.text
    user_id = r.json()["user"]["id"]
    old_session = anon_client.cookies.get("dk_session")
    from fastapi.testclient import TestClient

    with TestClient(app) as second:
        assert do_login(second, "owner@example.com").status_code == 200

        t1, t2, t3 = new_token(), new_token(), new_token()
        add_link(user_id, t1)
        add_link(user_id, t2)
        add_link(user_id, t3, timedelta(hours=-1))

        anon_client.cookies.clear()
        info = anon_client.get(f"/api/auth/password-link/{t1}")
        assert info.status_code == 200
        assert_no_store(info)
        assert info.json() == {"name": "Owner Name", "login": "owner@example.com"}

        for bad_token in (t3, "unknown-token"):
            for method in ("get", "post"):
                if method == "get":
                    resp = anon_client.get(f"/api/auth/password-link/{bad_token}")
                else:
                    resp = anon_client.post(
                        f"/api/auth/password-link/{bad_token}", json={"password": "newsecret1"}
                    )
                assert resp.status_code == 404
                assert resp.json()["detail"] == LINK_EXPIRED
                assert_no_store(resp)

        short = anon_client.post(f"/api/auth/password-link/{t1}", json={"password": "short"})
        assert short.status_code == 422
        assert anon_client.get(f"/api/auth/password-link/{t1}").status_code == 200

        used = anon_client.post(
            f"/api/auth/password-link/{t1}", json={"password": "brandnew123"}
        )
        assert used.status_code == 200, used.text
        assert_no_store(used)
        body = used.json()
        assert body["user"]["id"] == user_id
        assert "scrypt$" not in used.text and "brandnew123" not in used.text
        assert_cookie_flags(used)
        new_session = anon_client.cookies.get("dk_session")
        assert new_session and new_session != old_session

        assert anon_client.get("/api/auth/me").status_code == 200
        with TestClient(app) as old_client:
            assert (
                old_client.get(
                    "/api/auth/me", headers={"Cookie": f"dk_session={old_session}"}
                ).status_code
                == 401
            )
        assert second.get("/api/auth/me").status_code == 401

        for token in (t1, t2):
            assert anon_client.get(f"/api/auth/password-link/{token}").status_code == 404
        again = anon_client.post(
            f"/api/auth/password-link/{t1}", json={"password": "another123"}
        )
        assert again.status_code == 404
        assert again.json()["detail"] == LINK_EXPIRED

        with SessionLocal() as db:
            assert db.scalars(select(PasswordLink)).all() == []
            sessions = db.scalars(select(UserSession).where(UserSession.user_id == user_id)).all()
            assert len(sessions) == 1
            assert sessions[0].token_hash == hash_token(new_session)
            user = db.get(User, user_id)
            assert verify_password("brandnew123", user.password_hash) is True

        anon_client.cookies.clear()
        assert do_login(anon_client, "owner@example.com", "secret123").status_code == 401
        assert do_login(anon_client, "owner@example.com", "brandnew123").status_code == 200


# ===== shops =====


def test_create_shops_slug_rules_and_limit(anon_client):
    anon_client.cookies.clear()
    r = anon_client.post("/api/auth/shops", json={"name": "Hack"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Please log in"

    first = signup(anon_client, shop_name="My Shop", business_type="Beauty")
    assert first.status_code == 201, first.text
    first_shop = first.json()["shops"][0]

    r = anon_client.post(
        "/api/auth/shops", json={"name": "  My   Shop ", "business_type": "  Gadgets "}
    )
    assert r.status_code == 201, r.text
    assert_no_store(r)
    shop2 = r.json()
    assert set(shop2) == {"id", "name", "slug", "logo"}
    assert shop2["name"] == "My Shop"
    assert shop2["slug"] == "my-shop-2"
    assert shop2["logo"] == ""
    with SessionLocal() as db:
        merchant = db.get(Merchant, shop2["id"])
        assert merchant.business_type == "Gadgets"
        user = db.scalar(select(User).where(User.phone == "01712345678"))
        member = db.scalar(
            select(ShopMember).where(
                ShopMember.user_id == user.id, ShopMember.merchant_id == shop2["id"]
            )
        )
        assert member is not None and member.role == "owner"

    shop3 = anon_client.post("/api/auth/shops", json={"name": "My Shop"}).json()
    assert shop3["slug"] == "my-shop-3"
    me = me_body(anon_client)
    assert [s["id"] for s in me["shops"]] == [first_shop["id"], shop2["id"], shop3["id"]]

    long_name = "A" * 80
    long_shop = anon_client.post("/api/auth/shops", json={"name": long_name})
    assert long_shop.status_code == 201
    assert long_shop.json()["slug"] == "a" * 60
    long_shop2 = anon_client.post("/api/auth/shops", json={"name": long_name})
    assert long_shop2.status_code == 201
    assert long_shop2.json()["slug"] == "a" * 60 + "-2"

    bangla = anon_client.post("/api/auth/shops", json={"name": "দোকান"}).json()
    assert bangla["slug"] == "shop"
    bangla2 = anon_client.post("/api/auth/shops", json={"name": "দোকান"}).json()
    assert bangla2["slug"] == "shop-2"

    for bad in ("", "   ", "x" * 121):
        resp = anon_client.post("/api/auth/shops", json={"name": bad})
        assert resp.status_code == 422
    blank = anon_client.post("/api/auth/shops", json={"name": "   "})
    assert "Write your shop name" in error_text(blank)
    assert anon_client.post(
        "/api/auth/shops", json={"name": "Valid", "business_type": "x" * 41}
    ).status_code == 422


def test_shop_limit_twenty(anon_client):
    r = signup(anon_client, shop_name="Shop 1")
    assert r.status_code == 201
    for i in range(2, 21):
        resp = anon_client.post("/api/auth/shops", json={"name": f"Shop {i}"})
        assert resp.status_code == 201, (i, resp.text)
    assert len(me_body(anon_client)["shops"]) == 20
    over = anon_client.post("/api/auth/shops", json={"name": "Shop 21"})
    assert over.status_code == 409
    assert len(me_body(anon_client)["shops"]) == 20


# ===== route protection =====


def test_all_routes_require_login_and_shop_membership(anon_client):
    assert signup(anon_client, shop_name="Shop A").status_code == 201
    from fastapi.testclient import TestClient

    with TestClient(app) as other:
        b = signup(other, login="owner@example.com", shop_name="Shop B")
        assert b.status_code == 201, b.text
        b_shop_id = b.json()["shops"][0]["id"]

    public_auth = {
        ("POST", "/api/auth/signup"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/auth/password-link/{token}"),
        ("POST", "/api/auth/password-link/{token}"),
    }
    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield route
                continue
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)
            elif hasattr(route, "routes"):
                yield from walk(route.routes)

    seen_401 = set()
    seen_403 = set()
    with TestClient(app) as nocookie:
        for route in walk(app.routes):
            path = route.path
            if not path.startswith("/api"):
                continue
            if path == "/api/health" or path.startswith("/api/store/") or path == "/api/store":
                continue
            for method in sorted(route.methods):
                if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                    continue
                if (method, path) in public_auth:
                    continue
                concrete = re.sub(r"\{[^}]+\}", "1", path)
                r = nocookie.request(method, concrete, headers={"X-Shop-Id": "1"})
                assert r.status_code == 401, (method, path, r.status_code, r.text)
                assert r.json()["detail"] == "Please log in"
                if path.startswith("/api/auth/"):
                    assert_no_store(r)
                seen_401.add((method, path))

                if not path.startswith("/api/auth/"):
                    r2 = anon_client.request(method, concrete, headers={"X-Shop-Id": str(b_shop_id)})
                    assert r2.status_code == 403, (method, path, r2.status_code, r2.text)
                    assert r2.json()["detail"] == "You can't open this shop"
                    seen_403.add((method, path))

    assert ("POST", "/api/uploads") in seen_401
    assert ("POST", "/api/uploads") in seen_403
    assert ("GET", "/api/delivery/steadfast") in seen_401
    assert ("GET", "/api/delivery/steadfast") in seen_403
    assert ("GET", "/api/products") in seen_401
    assert ("GET", "/api/orders") in seen_401
    assert ("GET", "/api/stock") in seen_401
    assert ("GET", "/api/shop") in seen_401
    assert len(seen_403) >= 30
    assert seen_401 >= seen_403

    # Missing or malformed shop header, or a shop that does not exist.
    for bad_header in (None, "", "abc", "0", "-1", "1.5", "99999999999999999999"):
        headers = {} if bad_header is None else {"X-Shop-Id": bad_header}
        r = anon_client.get("/api/products", headers=headers)
        assert r.status_code == 400, (bad_header, r.text)
        assert r.json()["detail"] == "Choose a shop first"
    r = anon_client.get("/api/products", headers={"X-Shop-Id": "999999"})
    assert r.status_code == 403
    assert r.json()["detail"] == "You can't open this shop"


# ===== two accounts, two shops =====


def test_two_accounts_and_shops_are_isolated(anon_client):
    a = signup(
        anon_client,
        name="Ali Owner",
        login="01711111111",
        shop_name="Alpha",
        business_type="Beauty",
    )
    assert a.status_code == 201, a.text
    a_shop = a.json()["shops"][0]
    h_a = shop_header(a_shop["id"])

    from fastapi.testclient import TestClient

    with TestClient(app) as b_client:
        b = signup(
            b_client,
            name="Bina Owner",
            login="owner@example.com",
            shop_name="Alpha",
            business_type="Gadgets",
        )
        assert b.status_code == 201, b.text
        b_shop = b.json()["shops"][0]
        h_b = shop_header(b_shop["id"])
        assert a_shop["slug"] == "alpha"
        assert b_shop["slug"] == "alpha-2"
        assert a_shop["id"] != b_shop["id"]

        # Same product name gets the same slug in both shops.
        pa = anon_client.post(
            "/api/products",
            json={"name": "Lipstick", "price": 350, "stock": 5, "status": "published"},
            headers=h_a,
        )
        pb = b_client.post(
            "/api/products",
            json={"name": "Lipstick", "price": 200, "stock": 7, "status": "published"},
            headers=h_b,
        )
        assert pa.status_code == 201, pa.text
        assert pb.status_code == 201, pb.text
        pa, pb = pa.json(), pb.json()
        assert pa["slug"] == "lipstick" and pb["slug"] == "lipstick"
        assert pa["id"] != pb["id"]

        list_a = anon_client.get("/api/products", headers=h_a).json()
        list_b = b_client.get("/api/products", headers=h_b).json()
        assert [p["id"] for p in list_a["items"]] == [pa["id"]]
        assert [p["id"] for p in list_b["items"]] == [pb["id"]]

        # Reading or changing the other shop's product by id is 404.
        assert anon_client.get(f"/api/products/{pb['id']}", headers=h_a).status_code == 404
        assert anon_client.get(f"/api/products/{pb['id']}/overview", headers=h_a).status_code == 404
        assert anon_client.put(
            f"/api/products/{pb['id']}",
            json={"name": "Hacked", "price": 1, "slug": "hacked"},
            headers=h_a,
        ).status_code == 404
        assert anon_client.patch(
            f"/api/products/{pb['id']}/status", json={"status": "draft"}, headers=h_a
        ).status_code == 404
        assert anon_client.delete(f"/api/products/{pb['id']}", headers=h_a).status_code == 404
        assert b_client.get(f"/api/products/{pb['id']}", headers=h_b).json()["name"] == "Lipstick"

        # Categories are separate per shop.
        ca = anon_client.post("/api/categories", json={"name": "Face"}, headers=h_a)
        cb = b_client.post("/api/categories", json={"name": "Face"}, headers=h_b)
        assert ca.status_code == 201 and cb.status_code == 201
        ca, cb = ca.json(), cb.json()
        assert [c["id"] for c in anon_client.get("/api/categories", headers=h_a).json()["items"]] == [
            ca["id"]
        ]
        assert [c["id"] for c in b_client.get("/api/categories", headers=h_b).json()["items"]] == [
            cb["id"]
        ]
        assert anon_client.patch(
            f"/api/categories/{cb['id']}", json={"name": "Nope"}, headers=h_a
        ).status_code == 404
        assert anon_client.delete(f"/api/categories/{cb['id']}", headers=h_a).status_code == 404
        assert b_client.get("/api/categories", headers=h_b).json()["items"][0]["name"] == "Face"

        # Shop settings are separate; slugs never change.
        assert anon_client.put(
            "/api/shop", json={"name": "Alpha Beauty"}, headers=h_a
        ).status_code == 200
        sh_a = anon_client.get("/api/shop", headers=h_a).json()
        sh_b = b_client.get("/api/shop", headers=h_b).json()
        assert sh_a["name"] == "Alpha Beauty" and sh_a["slug"] == "alpha"
        assert sh_b["name"] == "Alpha" and sh_b["slug"] == "alpha-2"
        assert sh_b["business_type"] == "Gadgets"
        assert b_client.put(
            "/api/shop", json={"name": "Beta Gadgets"}, headers=h_b
        ).status_code == 200
        assert anon_client.get("/api/shop", headers=h_a).json()["name"] == "Alpha Beauty"

        # Delivery settings are separate.
        defaults = {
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
        r = anon_client.put(
            "/api/delivery",
            json={**defaults, "from_district": "Dhaka City", "same_fee": 50, "other_fee": 100},
            headers=h_a,
        )
        assert r.status_code == 200, r.text
        r = b_client.put(
            "/api/delivery",
            json={**defaults, "from_district": "Khulna", "same_fee": 70, "other_fee": 90},
            headers=h_b,
        )
        assert r.status_code == 200, r.text
        da = anon_client.get("/api/delivery", headers=h_a).json()
        db_del = b_client.get("/api/delivery", headers=h_b).json()
        assert (da["from_district"], da["same_fee"], da["other_fee"]) == ("Dhaka City", 50, 100)
        assert (db_del["from_district"], db_del["same_fee"], db_del["other_fee"]) == (
            "Khulna",
            70,
            90,
        )
        qa = anon_client.get(
            "/api/delivery/quote",
            params={"district": "Dhaka City", "subtotal": 500},
            headers=h_a,
        ).json()
        qb = b_client.get(
            "/api/delivery/quote",
            params={"district": "Dhaka City", "subtotal": 500},
            headers=h_b,
        ).json()
        assert qa["fee"] == 50 and qb["fee"] == 90

        # Stock, movements and stock settings are separate.
        assert anon_client.patch(
            f"/api/stock/{pa['id']}", json={"stock": 9, "note": "count"}, headers=h_a
        ).status_code == 200
        assert anon_client.post(
            f"/api/stock/{pb['id']}/adjust",
            json={"mode": "add", "qty": 1, "reason": "restock", "note": ""},
            headers=h_a,
        ).status_code == 404
        assert anon_client.patch(
            f"/api/stock/{pb['id']}/settings", json={"low_stock_at": 2}, headers=h_a
        ).status_code == 404
        sa = anon_client.get("/api/stock", headers=h_a).json()
        sb = b_client.get("/api/stock", headers=h_b).json()
        assert [i["id"] for i in sa["items"]] == [pa["id"]]
        assert [i["id"] for i in sb["items"]] == [pb["id"]]
        assert sa["items"][0]["stock"] == 9 and sb["items"][0]["stock"] == 7
        ma = anon_client.get("/api/stock/movements", headers=h_a).json()["items"]
        mb = b_client.get("/api/stock/movements", headers=h_b).json()["items"]
        assert {m["product_id"] for m in ma} == {pa["id"]}
        assert {m["product_id"] for m in mb} == {pb["id"]}
        assert any(m["note"] == "count" for m in ma)
        assert all(m["note"] != "count" for m in mb)

        # Storefront orders land in the right shop; order numbers are independent.
        qa_store = anon_client.get(
            "/api/store/alpha/quote", params={"district": "Dhaka City", "subtotal": 350}
        ).json()
        qb_store = b_client.get(
            "/api/store/alpha-2/quote", params={"district": "Dhaka City", "subtotal": 200}
        ).json()
        oa = anon_client.post(
            "/api/store/alpha/orders",
            json=order_payload(pa["id"], 350 + qa_store["fee"]),
        )
        ob = b_client.post(
            "/api/store/alpha-2/orders",
            json=order_payload(pb["id"], 200 + qb_store["fee"]),
        )
        assert oa.status_code == 201, oa.text
        assert ob.status_code == 201, ob.text
        assert oa.json()["order_no"] == "1001"
        assert ob.json()["order_no"] == "1001"
        assert oa.json()["items"][0]["name"] == "Lipstick"
        assert oa.json()["items"][0]["price"] == 350
        assert ob.json()["items"][0]["price"] == 200

        list_oa = anon_client.get("/api/orders", headers=h_a).json()["items"]
        list_ob = b_client.get("/api/orders", headers=h_b).json()["items"]
        assert len(list_oa) == 1 and len(list_ob) == 1
        oa_id, ob_id = list_oa[0]["id"], list_ob[0]["id"]
        assert list_oa[0]["merchant_id"] == a_shop["id"]
        assert list_ob[0]["merchant_id"] == b_shop["id"]
        assert anon_client.get(f"/api/orders/{ob_id}", headers=h_a).status_code == 404
        assert anon_client.patch(
            f"/api/orders/{ob_id}/status", json={"status": "confirmed"}, headers=h_a
        ).status_code == 404
        assert anon_client.post(
            f"/api/orders/{ob_id}/payment", json={"amount": 1}, headers=h_a
        ).status_code == 404
        assert b_client.get(f"/api/orders/{ob_id}", headers=h_b).json()["status"] == "pending"

        # The same product slug works on both storefronts.
        detail_a = anon_client.get("/api/store/alpha/products/lipstick")
        detail_b = b_client.get("/api/store/alpha-2/products/lipstick")
        assert detail_a.status_code == 200 and detail_a.json()["id"] == pa["id"]
        assert detail_b.status_code == 200 and detail_b.json()["id"] == pb["id"]

        # One account with two shops switches by header.
        second = anon_client.post("/api/auth/shops", json={"name": "Second Shop"}, headers=h_a)
        assert second.status_code == 201, second.text
        second_shop = second.json()
        me = me_body(anon_client)
        assert [s["id"] for s in me["shops"]] == [a_shop["id"], second_shop["id"]]
        h_second = shop_header(second_shop["id"])
        assert anon_client.get("/api/products", headers=h_second).json()["total"] == 0
        p2 = anon_client.post(
            "/api/products",
            json={"name": "Soap", "price": 100, "stock": 2},
            headers=h_second,
        )
        assert p2.status_code == 201, p2.text
        assert p2.json()["merchant_id"] == second_shop["id"]
        assert [p["id"] for p in anon_client.get("/api/products", headers=h_a).json()["items"]] == [
            pa["id"]
        ]
        assert [
            p["id"] for p in anon_client.get("/api/products", headers=h_second).json()["items"]
        ] == [p2.json()["id"]]
        assert anon_client.get("/api/products", headers=h_b).status_code == 403
        assert anon_client.get("/api/products", headers=shop_header(second_shop["id"])).status_code == 200


# ===== password_link.py =====


def test_password_link_script(anon_client):
    def run(*args):
        return subprocess.run(
            [sys.executable, str(API_DIR / "scripts" / "password_link.py"), *args],
            cwd=str(API_DIR),
            capture_output=True,
            text=True,
            timeout=60,
        )

    missing = run("--login", "01911112222", "--shop", "freshbazaar", "--shop", "no-such-shop")
    assert missing.returncode != 0
    assert "no-such-shop" in (missing.stderr + missing.stdout)
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.phone == "01911112222")) is None

    made = run(
        "--login",
        "+880 1911-112222",
        "--name",
        "  First   Owner ",
        "--shop",
        "freshbazaar",
        "--base-url",
        "https://panel.example.com/",
    )
    assert made.returncode == 0, made.stderr
    link = made.stdout.strip()
    assert link.startswith("https://panel.example.com/#/set-password/")
    token = link.rsplit("/", 1)[1]

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.phone == "01911112222"))
        assert user is not None
        assert user.name == "First Owner"
        assert user.email is None
        assert user.password_hash == ""
        member = db.scalar(
            select(ShopMember).where(ShopMember.user_id == user.id, ShopMember.merchant_id == 1)
        )
        assert member is not None and member.role == "owner"
        link_row = db.get(PasswordLink, hash_token(token))
        assert link_row is not None
        assert link_row.user_id == user.id
        expires_in = link_row.expires_at - datetime.now(timezone.utc)
        assert timedelta(hours=23) < expires_in <= timedelta(hours=24)
        user_id = user.id

    info = anon_client.get(f"/api/auth/password-link/{token}")
    assert info.status_code == 200
    assert info.json() == {"name": "First Owner", "login": "01911112222"}

    # Existing account: a new link is created and a second shop membership added.
    with SessionLocal() as db:
        shop = Merchant(name="Second Shop", slug="second-shop")
        db.add(shop)
        db.commit()
        shop_id = shop.id
    again = run("--login", "01911112222", "--shop", "second-shop")
    assert again.returncode == 0, again.stderr
    token2 = again.stdout.strip().rsplit("/", 1)[1]
    assert token2 != token
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.phone == "01911112222")).all()) == 1
        assert db.get(User, user_id).password_hash == ""
        member = db.scalar(
            select(ShopMember).where(ShopMember.user_id == user_id, ShopMember.merchant_id == shop_id)
        )
        assert member is not None and member.role == "owner"
        assert db.get(PasswordLink, hash_token(token2)) is not None

    used = anon_client.post(
        f"/api/auth/password-link/{token}", json={"password": "ownerpass1"}
    )
    assert used.status_code == 200, used.text
    assert "ownerpass1" not in used.text
    anon_client.cookies.clear()
    login_ok = do_login(anon_client, "01911112222", "ownerpass1")
    assert login_ok.status_code == 200
    login_bad = do_login(anon_client, "01911112222", "wrongpass")
    assert login_bad.status_code == 401

    bad_login = run("--login", "not-an-email", "--shop", "freshbazaar")
    assert bad_login.returncode != 0
    assert "Write a mobile number or email" in (bad_login.stderr + bad_login.stdout)
