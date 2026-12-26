from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_merchant_id
from ..models import Merchant
from ..schemas import ShopOut, ShopUpdate

router = APIRouter(prefix="/api/shop", tags=["shop"])


def _get_or_404(db: Session, merchant_id: int) -> Merchant:
    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(status_code=404, detail="Shop not found")
    return merchant


@router.get("", response_model=ShopOut)
def get_shop(
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _get_or_404(db, merchant_id)


@router.put("", response_model=ShopOut)
def update_shop(
    payload: ShopUpdate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    merchant = _get_or_404(db, merchant_id)
    for key, value in payload.model_dump().items():
        setattr(merchant, key, value)
    db.commit()
    db.refresh(merchant)
    return merchant
