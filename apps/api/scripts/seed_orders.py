"""Seed realistic demo orders (COD, Bangladesh) for the FreshBazaar shop.

Usage (from apps/api):
    uv run python scripts/seed_orders.py            # only if the merchant has no orders
    uv run python scripts/seed_orders.py --reset    # wipe orders and re-seed

Deterministic (fixed random seed) so every environment gets the same data.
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
from app.models import Merchant, Order, OrderItem, Product  # noqa: E402

ORDER_COUNT = 140  # matches the demo "140 orders" target

NAMES = [
    "Nusrat Jahan", "Tanvir Ahmed", "Sadia Islam", "Rakib Hasan", "Farhana Akter",
    "Mehedi Hasan", "Jannatul Ferdous", "Arif Hossain", "Sumaiya Rahman", "Shakib Al Amin",
    "Tasnim Chowdhury", "Rafiqul Islam", "Mim Akter", "Imran Kabir", "Sabrina Sultana",
    "Nazmul Haque", "Ayesha Siddika", "Mahmudul Hasan", "Ruma Begum", "Sajib Das",
    "Anika Tabassum", "Fahim Shahriar", "Lamia Haque", "Rezaul Karim", "Sharmin Akter",
    "Tahsin Ahmed", "Nadia Sultana", "Hasan Mahmud", "Rokeya Khatun", "Sabbir Rahman",
    "Mariam Akter", "Ashiqur Rahman", "Tania Islam", "Kamrul Hasan", "Sultana Razia",
    "Riad Hossain", "Maliha Rahman", "Sohel Rana", "Dilruba Afroz", "Jubayer Alam",
]

AREAS = {
    "Dhaka": ["Dhanmondi", "Mirpur", "Uttara", "Banani", "Gulshan", "Mohammadpur", "Badda", "Jatrabari", "Shyamoli", "Khilgaon", "Tejgaon", "Bashundhara R/A"],
    "Chattogram": ["Agrabad", "GEC Circle", "Nasirabad", "Khulshi", "Halishahar"],
    "Sylhet": ["Zindabazar", "Amberkhana", "Subhanighat"],
    "Khulna": ["Sonadanga", "Khalishpur", "Boyra"],
    "Rajshahi": ["Shaheb Bazar", "Uposhohor", "Kazla"],
    "Barishal": ["Band Road", "Rupatoli", "Nathullabad"],
    "Rangpur": ["Dhap", "Jahaj Company", "Kellaband"],
    "Mymensingh": ["Ganginarpar", "Charpara", "Kewatkhali"],
    "Cumilla": ["Kandirpar", "Laksam Road"],
    "Narayanganj": ["Chashara", "Rupganj"],
}
CITY_WEIGHTS = [55, 14, 8, 6, 5, 3, 3, 2, 2, 2]

NOTES = [
    "Please call before delivery",
    "Deliver after 5 PM",
    "Fragile — handle carefully",
    "Call on the way, gate is locked",
    "Deliver to office address in the morning",
    "Customer will pay with cash, keep change ready",
    "Gift parcel — do not include price slip",
]

ADDRESS_TEMPLATES = [
    "House {h}, Road {r}, {area}",
    "Flat {f}, Building {b}, {area}",
    "Holding {h}, {area}",
    "House {h}, Block {blk}, {area}",
]


EVENT_LABELS = {
    "placed": "Order placed",
    "confirmed": "Order confirmed",
    "shipped": "Marked as shipped",
    "delivered": "Delivered — COD collected",
    "cancelled": "Order cancelled",
    "returned": "Parcel returned",
}
STATUS_PATHS = {
    "pending": ["placed"],
    "confirmed": ["placed", "confirmed"],
    "shipped": ["placed", "confirmed", "shipped"],
    "delivered": ["placed", "confirmed", "shipped", "delivered"],
    "cancelled": ["placed", "cancelled"],
    "returned": ["placed", "confirmed", "shipped", "returned"],
}


def _events_for(status: str, placed_at: datetime, now: datetime) -> list[dict]:
    steps = STATUS_PATHS[status]
    span = max(60, int((now - placed_at).total_seconds()))
    events = []
    for i, step in enumerate(steps):
        if i == 0:
            at = placed_at
        else:
            frac = (i / len(steps)) * 0.85 + 0.05
            at = placed_at + timedelta(seconds=int(span * frac))
        events.append({"label": EVENT_LABELS[step], "at": at.isoformat()})
    return events


def _status_for(minutes_ago: int, rng: random.Random) -> str:
    if minutes_ago <= 24 * 60:
        return rng.choices(
            ["pending", "confirmed", "shipped", "delivered"], weights=[45, 35, 15, 5], k=1
        )[0]
    if minutes_ago <= 4 * 24 * 60:
        return rng.choices(
            ["pending", "confirmed", "shipped", "delivered", "cancelled", "returned"],
            weights=[18, 24, 24, 26, 5, 3],
            k=1,
        )[0]
    return rng.choices(
        ["pending", "confirmed", "shipped", "delivered", "cancelled", "returned"],
        weights=[7, 5, 6, 66, 10, 6],
        k=1,
    )[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo orders")
    parser.add_argument("--reset", action="store_true", help="Delete existing orders first")
    args = parser.parse_args()

    with SessionLocal() as db:
        merchant = db.get(Merchant, DEFAULT_MERCHANT_ID)
        if merchant is None:
            print("Merchant not found — run scripts/seed.py first.")
            return

        existing = (
            db.scalar(
                select(func.count()).select_from(Order).where(Order.merchant_id == merchant.id)
            )
            or 0
        )
        if existing and not args.reset:
            print(f"{existing} orders already exist — nothing to do (use --reset to re-seed).")
            return
        if existing:
            db.execute(delete(Order).where(Order.merchant_id == merchant.id))
            db.flush()

        products = db.scalars(
            select(Product).where(Product.merchant_id == merchant.id, Product.price <= 3500).order_by(Product.id)
        ).all()
        if not products:
            print("No products found — run scripts/seed.py first.")
            return

        rng = random.Random(20261220)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

        # 8 fresh orders within the last ~9 hours, 132 spread across the previous 32 days.
        minutes = [rng.randint(8, 540) for _ in range(8)] + [rng.randint(600, 32 * 24 * 60) for _ in range(ORDER_COUNT - 8)]
        minutes.sort(reverse=True)  # oldest first → order numbers grow with time

        created = 0
        for idx, mins in enumerate(minutes):
            placed_at = now - timedelta(minutes=mins)
            status = _status_for(mins, rng)

            city = rng.choices(list(AREAS.keys()), weights=CITY_WEIGHTS, k=1)[0]
            area = rng.choice(AREAS[city])
            addr = rng.choice(ADDRESS_TEMPLATES).format(
                h=rng.randint(1, 95), r=rng.randint(1, 18), f=rng.randint(1, 12),
                b=rng.choice(["A", "B", "C", "D"]), blk=rng.choice(["A", "B", "C", "D"]), area=area,
            )

            n_items = rng.choices([1, 2, 3, 4], weights=[45, 32, 17, 6], k=1)[0]
            picked = rng.sample(products, k=min(n_items, len(products)))
            order_items, subtotal = [], 0
            for prod in picked:
                qty = rng.choices([1, 2, 3], weights=[76, 19, 5], k=1)[0]
                subtotal += prod.price * qty
                order_items.append(
                    OrderItem(
                        product_id=prod.id,
                        name=prod.name,
                        variant="",
                        image=prod.img or (prod.photos[0] if prod.photos else ""),
                        price=prod.price,
                        qty=qty,
                        deducted_qty=qty if status in ("shipped", "delivered") else 0,
                    )
                )

            delivery_fee = 0 if subtotal >= 1000 else (60 if city == "Dhaka" else 120)
            discount = 0
            if subtotal >= 800 and rng.random() < 0.12:
                discount = rng.choice([50, 100, 150])
            total = subtotal + delivery_fee - discount

            order = Order(
                merchant_id=merchant.id,
                order_no=str(1001 + idx),
                customer_name=rng.choice(NAMES),
                customer_phone="01" + str(rng.choice([3, 4, 5, 6, 7, 8, 9])) + "".join(rng.choices("0123456789", k=8)),
                customer_address=addr,
                city=city,
                note=rng.choice(NOTES) if rng.random() < 0.22 else "",
                status=status,
                payment_method="cod",
                subtotal=subtotal,
                delivery_fee=delivery_fee,
                discount=discount,
                total=total,
                paid_amount=total if status == "delivered" else 0,
                merchant_note="",
                events=_events_for(status, placed_at, now),
                created_at=placed_at,
                updated_at=placed_at,
                items=order_items,
            )
            db.add(order)
            created += 1

        db.commit()

        rows = db.execute(
            select(Order.status, func.count()).where(Order.merchant_id == merchant.id).group_by(Order.status)
        ).all()
        print(f"Seeded {created} orders for '{merchant.name}': " + ", ".join(f"{s}={c}" for s, c in sorted(rows)))


if __name__ == "__main__":
    main()
