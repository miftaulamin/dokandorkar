"""Shared category helpers.

Products store their category *name*; the `categories` table holds the details
(Bangla name, photo, order, visibility). Every write to `Product.category` goes
through `resolve_category` so the two never drift apart.
"""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import Category
from .schemas import slugify


def find_category(db: Session, merchant_id: int, name: str) -> Category | None:
    return db.scalar(
        select(Category).where(
            Category.merchant_id == merchant_id, func.lower(Category.name) == func.lower(name)
        )
    )


def unique_category_slug(db: Session, merchant_id: int, name: str) -> str:
    base = slugify(name, fallback="category")
    slug, n = base, 2
    while db.scalar(
        select(Category.id).where(Category.merchant_id == merchant_id, Category.slug == slug)
    ):
        slug = f"{base}-{n}"
        n += 1
    return slug


def next_position(db: Session, merchant_id: int) -> int:
    last = db.scalar(
        select(func.max(Category.position)).where(Category.merchant_id == merchant_id)
    )
    return 0 if last is None else last + 1


def resolve_category(db: Session, merchant_id: int, name: str) -> str:
    """Return the saved spelling of a category, creating it when it is new."""
    if not name:
        return ""
    existing = find_category(db, merchant_id, name)
    if existing is not None:
        return existing.name
    db.execute(
        insert(Category)
        .values(
            merchant_id=merchant_id,
            name=name,
            slug=unique_category_slug(db, merchant_id, name),
            position=next_position(db, merchant_id),
        )
        .on_conflict_do_nothing()
    )
    saved = find_category(db, merchant_id, name)
    return saved.name if saved is not None else name


def category_names(db: Session, merchant_id: int) -> list[str]:
    """All category names in the merchant's own order (used by filters and forms)."""
    return list(
        db.scalars(
            select(Category.name)
            .where(Category.merchant_id == merchant_id)
            .order_by(Category.position, Category.id)
        )
    )
