from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..categories import find_category, next_position, unique_category_slug
from ..db import get_db
from ..deps import get_merchant_id
from ..models import Category, Product
from ..schemas import CategoryCreate, CategoryList, CategoryOrder, CategoryOut, CategoryPatch

router = APIRouter(prefix="/api/categories", tags=["categories"])


def _get_or_404(db: Session, category_id: int, merchant_id: int) -> Category:
    category = db.scalar(
        select(Category).where(Category.id == category_id, Category.merchant_id == merchant_id)
    )
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return category


def _product_count(db: Session, merchant_id: int, name: str) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Product)
            .where(Product.merchant_id == merchant_id, Product.category == name)
        )
        or 0
    )


def _out(category: Category, products: int) -> CategoryOut:
    out = CategoryOut.model_validate(category)
    out.products = products
    return out


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A category with this name already exists")


@router.get("", response_model=CategoryList)
def list_categories(
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    counts: dict[str, int] = {
        name: n
        for name, n in db.execute(
            select(Product.category, func.count())
            .where(Product.merchant_id == merchant_id)
            .group_by(Product.category)
        )
    }
    rows = db.scalars(
        select(Category)
        .where(Category.merchant_id == merchant_id)
        .order_by(Category.position, Category.id)
    ).all()
    return CategoryList(
        items=[_out(c, counts.get(c.name, 0)) for c in rows],
        total=len(rows),
        uncategorized=counts.get("", 0),
    )


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    if find_category(db, merchant_id, payload.name) is not None:
        raise HTTPException(status_code=409, detail="A category with this name already exists")
    category = Category(
        merchant_id=merchant_id,
        slug=unique_category_slug(db, merchant_id, payload.name),
        position=next_position(db, merchant_id),
        **payload.model_dump(),
    )
    db.add(category)
    _commit(db)
    return _out(category, 0)


@router.put("/order", status_code=204)
def reorder_categories(
    payload: CategoryOrder,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    rows = {c.id: c for c in db.scalars(select(Category).where(Category.merchant_id == merchant_id))}
    if sorted(payload.ids) != sorted(rows):
        raise HTTPException(
            status_code=409, detail="The category list has changed — reload and try again"
        )
    for position, category_id in enumerate(payload.ids):
        rows[category_id].position = position
    db.commit()
    return Response(status_code=204)


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    payload: CategoryPatch,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    category = _get_or_404(db, category_id, merchant_id)
    data = payload.model_dump(exclude_unset=True)
    new_name = data.get("name", category.name)
    if new_name != category.name:
        clash = find_category(db, merchant_id, new_name)
        if clash is not None and clash.id != category.id:
            raise HTTPException(status_code=409, detail="A category with this name already exists")
        # Products store the name, so a rename carries them along. The slug stays: shared links keep working.
        db.execute(
            update(Product)
            .where(Product.merchant_id == merchant_id, Product.category == category.name)
            .values(category=new_name)
        )
    for key, value in data.items():
        setattr(category, key, value)
    _commit(db)
    return _out(category, _product_count(db, merchant_id, category.name))


@router.delete("/{category_id}", status_code=204)
def delete_category(
    category_id: int,
    move_to: int | None = None,
    uncategorize: bool = False,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    """Delete a category. Products are never deleted: they move to `move_to`, or lose their category."""
    category = _get_or_404(db, category_id, merchant_id)
    target = ""
    if move_to is not None:
        if move_to == category_id:
            raise HTTPException(status_code=422, detail="Choose a different category to move products to")
        target = _get_or_404(db, move_to, merchant_id).name
    elif not uncategorize and _product_count(db, merchant_id, category.name):
        raise HTTPException(
            status_code=409, detail="This category has products — choose where to move them first"
        )
    db.execute(
        update(Product)
        .where(Product.merchant_id == merchant_id, Product.category == category.name)
        .values(category=target)
    )
    db.delete(category)
    db.commit()
    return Response(status_code=204)
