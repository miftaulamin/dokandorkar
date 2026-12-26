"""Make a password-set link for an account (first owner or forgotten password).

Usage (from apps/api):
    uv run python scripts/password_link.py --login 01712345678 --name "Shop Owner" --shop freshbazaar
    uv run python scripts/password_link.py --login owner@example.com --shop freshbazaar --base-url https://panel.example.com
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import Merchant, PasswordLink, ShopMember, User  # noqa: E402
from app.schemas import canonical_login, squash_spaces  # noqa: E402
from app.security import hash_token, new_token  # noqa: E402

LINK_HOURS = 24


def _make_link(login: str, name: str, slugs: list[str], base_url: str) -> str:
    is_email = "@" in login
    cond = (User.email == login) if is_email else (User.phone == login)
    with SessionLocal() as db:
        shops = []
        seen: set[str] = set()
        for raw in slugs:
            slug = (raw or "").strip()
            if slug in seen:
                continue
            seen.add(slug)
            shop = db.scalar(select(Merchant).where(Merchant.slug == slug))
            if shop is None:
                raise LookupError(f"Shop '{slug}' not found — nothing was changed.")
            shops.append(shop)

        user = db.scalar(select(User).where(cond))
        if user is None:
            cleaned = squash_spaces(name.strip()) if name else ""
            user = User(
                name=cleaned or login,
                email=login if is_email else None,
                phone=None if is_email else login,
                password_hash="",
            )
            db.add(user)
            db.flush()

        member_of = set(
            db.scalars(
                select(ShopMember.merchant_id).where(ShopMember.user_id == user.id)
            ).all()
        )
        for shop in shops:
            if shop.id not in member_of:
                db.add(ShopMember(user_id=user.id, merchant_id=shop.id, role="owner"))
                member_of.add(shop.id)

        token = new_token()
        db.add(
            PasswordLink(
                token_hash=hash_token(token),
                user_id=user.id,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=LINK_HOURS),
            )
        )
        db.commit()

    return f"{base_url.rstrip('/')}/#/set-password/{token}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a password link for a shop owner")
    parser.add_argument("--login", required=True, help="Mobile number or email")
    parser.add_argument("--name", default="", help="Account name (used when the account is new)")
    parser.add_argument(
        "--shop", action="append", default=[], help="Shop slug to give owner access to (repeatable)"
    )
    parser.add_argument(
        "--base-url", default="http://localhost:8000", help="Panel address for the link"
    )
    args = parser.parse_args()

    try:
        login = canonical_login(args.login)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)

    try:
        link = _make_link(login, args.name, list(args.shop), args.base_url)
    except LookupError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
    print(link)


if __name__ == "__main__":
    main()
