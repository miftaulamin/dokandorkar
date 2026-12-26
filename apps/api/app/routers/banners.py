from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_merchant_id
from ..models import Merchant
from ..schemas import BannersIn, BannersOut, clean_banners

router = APIRouter(prefix="/api/banners", tags=["banners"])


def _get_or_404(db: Session, merchant_id: int) -> Merchant:
    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(status_code=404, detail="Shop not found")
    return merchant


def _out(merchant: Merchant) -> BannersOut:
    return BannersOut(**clean_banners(merchant.banners))


@router.get("", response_model=BannersOut)
def get_banners(
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _out(_get_or_404(db, merchant_id))


@router.put("", response_model=BannersOut)
def update_banners(
    payload: BannersIn,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    merchant = _get_or_404(db, merchant_id)
    data = payload.model_dump()
    merchant.banners = {"main": data["main"], "side": data["side"]}
    db.commit()
    db.refresh(merchant)
    return _out(merchant)
