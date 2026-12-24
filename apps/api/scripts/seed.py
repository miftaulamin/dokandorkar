"""Seed the local database with the demo Keshwood catalogue.

Usage (from apps/api):
    uv run python scripts/seed.py            # only if the merchant has no products
    uv run python scripts/seed.py --reset    # wipe the demo merchant's products and re-seed
"""

import argparse
import json
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import delete, func, select  # noqa: E402

from app.categories import resolve_category  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.deps import DEFAULT_MERCHANT_ID  # noqa: E402
from app.models import Merchant, Product  # noqa: E402
from app.schemas import ProductCreate  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the demo catalogue")
    parser.add_argument("--reset", action="store_true", help="Delete existing products first")
    args = parser.parse_args()

    with SessionLocal() as db:
        merchant = db.get(Merchant, DEFAULT_MERCHANT_ID)
        if merchant is None:
            merchant = Merchant(id=DEFAULT_MERCHANT_ID, name="FreshBazaar", slug="freshbazaar")
            db.add(merchant)
            db.flush()

        existing = (
            db.scalar(
                select(func.count()).select_from(Product).where(Product.merchant_id == merchant.id)
            )
            or 0
        )
        if existing and not args.reset:
            print(f"{existing} products already exist — nothing to do (use --reset to re-seed).")
            return
        if existing:
            db.execute(delete(Product).where(Product.merchant_id == merchant.id))
            db.flush()

        rows = json.loads((API_DIR / "data" / "seed_products.json").read_text(encoding="utf-8"))
        # Insert in reverse so the default "newest first" listing shows the catalogue in its natural order.
        for row in reversed(rows):
            data = ProductCreate(**row).model_dump()
            data["category"] = resolve_category(db, merchant.id, data["category"])
            db.add(Product(merchant_id=merchant.id, **data))
        db.commit()

        total = db.scalar(
            select(func.count()).select_from(Product).where(Product.merchant_id == merchant.id)
        )
        print(f"Seeded {total} products for merchant '{merchant.name}'.")


if __name__ == "__main__":
    main()
