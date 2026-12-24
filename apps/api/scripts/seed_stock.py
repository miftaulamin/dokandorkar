"""Seed demo stock movements (restocks, corrections) for the FreshBazaar shop.

Usage (from apps/api):
    uv run python scripts/seed_stock.py            # only if the merchant has no movements
    uv run python scripts/seed_stock.py --reset    # wipe movements and re-seed
"""

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import delete, func, select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.deps import DEFAULT_MERCHANT_ID  # noqa: E402
from app.models import Merchant, Product, StockMovement  # noqa: E402

RESTOCK_NOTES = [
    "New shipment received",
    "Restock from supplier",
    "Returned from courier — back in stock",
    "Supplier delivery — warehouse intake",
]
NEGATIVE_NOTES = [
    "Stock count correction — damaged units",
    "Shelf count fix — missing units",
    "Returned to supplier",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo stock movements")
    parser.add_argument("--reset", action="store_true", help="Delete existing movements first")
    args = parser.parse_args()

    with SessionLocal() as db:
        merchant = db.get(Merchant, DEFAULT_MERCHANT_ID)
        if merchant is None:
            print("Merchant not found — run scripts/seed.py first.")
            return

        existing = (
            db.scalar(
                select(func.count())
                .select_from(StockMovement)
                .where(StockMovement.merchant_id == merchant.id)
            )
            or 0
        )
        if existing and not args.reset:
            print(f"{existing} stock movements already exist — nothing to do (use --reset to re-seed).")
            return
        if existing:
            db.execute(delete(StockMovement).where(StockMovement.merchant_id == merchant.id))
            db.flush()

        products = db.scalars(
            select(Product).where(Product.merchant_id == merchant.id).order_by(Product.id)
        ).all()
        if not products:
            print("No products found — run scripts/seed.py first.")
            return

        rng = random.Random(20261221)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

        lows = [p for p in products if 0 < p.stock <= 3]
        outs = [p for p in products if p.stock <= 0]
        highs = [p for p in products if p.stock > 15]
        chosen = (
            rng.sample(outs, min(4, len(outs)))
            + rng.sample(lows, min(6, len(lows)))
            + rng.sample(highs, min(8, len(highs)))
        )

        for product in chosen:
            if product.stock <= 0:
                before = rng.randint(2, 8)
                after = product.stock
                note = "Sold out — reorder from supplier"
                reason = "sold_elsewhere"
            elif product.stock <= 3:
                cut = rng.choice([6, 8, 10, 12, 15])
                before = product.stock + cut
                after = product.stock
                note = rng.choice(NEGATIVE_NOTES)
                reason = "damaged" if "damaged" in note else "correction"
            else:
                added = min(product.stock, rng.choice([10, 12, 15, 20, 24, 30, 40]))
                if added == 0:
                    added = 5
                before = product.stock - added
                after = product.stock
                note = rng.choice(RESTOCK_NOTES)
                reason = "restock"

            created = now - timedelta(minutes=rng.randint(5, 12 * 24 * 60))
            db.add(
                StockMovement(
                    merchant_id=merchant.id,
                    product_id=product.id,
                    product_name=product.name,
                    delta=after - before,
                    stock_before=before,
                    stock_after=after,
                    reason=reason,
                    note=note,
                    created_at=created,
                )
            )

        db.commit()
        total = db.scalar(
            select(func.count())
            .select_from(StockMovement)
            .where(StockMovement.merchant_id == merchant.id)
        )
        print(f"Seeded {total} stock movements for '{merchant.name}'.")


if __name__ == "__main__":
    main()
