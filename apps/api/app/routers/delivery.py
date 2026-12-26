from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_merchant_id
from ..districts import DISTRICTS, districts_in_lane, lane_of, lanes_for
from ..models import CourierRate, DeliverySettings
from ..schemas import (
    DeliveryOut,
    DeliveryUpdate,
    QuoteOut,
    SteadfastOut,
    SteadfastRateOut,
)
from ..steadfast_rates import SteadfastUnavailable, fetch_rates

router = APIRouter(prefix="/api/delivery", tags=["delivery"])

COURIER = "steadfast"
WEIGHTS = (500, 1000, 2000, 3000, 5000)
RATE_MAX_AGE = timedelta(days=7)
REFRESH_MIN_AGE = timedelta(minutes=1)
NO_RATES_DETAIL = "Get the Steadfast prices first"
UNAVAILABLE_DETAIL = "Steadfast did not answer. Try again in a minute, or use your own prices."
UNKNOWN_DISTRICT_DETAIL = "Choose a district from the list"


def _defaults() -> dict:
    return {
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


def _settings_dict(row: DeliverySettings | None) -> dict:
    if row is None:
        return _defaults()
    return {
        "mode": row.mode,
        "from_district": row.from_district,
        "weight_g": row.weight_g,
        "same_fee": row.same_fee,
        "other_fee": row.other_fee,
        "special": list(row.special or []),
        "fixes": dict(row.fixes or {}),
        "free_over": row.free_over,
        "same_days": row.same_days,
        "other_days": row.other_days,
    }


def _saved_rates(db: Session, from_district: str, weight_g: int) -> dict[str, tuple[int, datetime]]:
    rows = db.scalars(
        select(CourierRate).where(
            CourierRate.courier == COURIER,
            CourierRate.from_district == from_district,
            CourierRate.weight_g == weight_g,
        )
    ).all()
    return {row.lane: (row.charge, row.fetched_at) for row in rows}


def _has_all_rates(db: Session, from_district: str, weight_g: int) -> bool:
    lanes = lanes_for(from_district)
    saved = _saved_rates(db, from_district, weight_g)
    return bool(lanes) and all(lane in saved for lane in lanes)


def _steadfast_out(
    from_district: str,
    weight_g: int,
    charges: dict[str, int],
    fetched_at: datetime,
    stale: bool,
) -> SteadfastOut:
    lanes = lanes_for(from_district)
    return SteadfastOut(
        from_district=from_district,
        weight_g=weight_g,
        fetched_at=fetched_at,
        stale=stale,
        rates=[
            SteadfastRateOut(
                lane=lane,
                charge=charges[lane],
                districts=districts_in_lane(from_district, lane),
            )
            for lane in lanes
            if lane in charges
        ],
    )


def _delivery_out(db: Session, merchant_id: int) -> DeliveryOut:
    data = _settings_dict(db.get(DeliverySettings, merchant_id))
    return DeliveryOut(**data, districts=list(DISTRICTS))


@router.get("", response_model=DeliveryOut)
def get_delivery(
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return _delivery_out(db, merchant_id)


@router.put("", response_model=DeliveryOut)
def update_delivery(
    payload: DeliveryUpdate,
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    if payload.mode == "steadfast":
        if not payload.from_district or not _has_all_rates(
            db, payload.from_district, payload.weight_g
        ):
            raise HTTPException(status_code=422, detail=NO_RATES_DETAIL)
    row = db.get(DeliverySettings, merchant_id)
    if row is None:
        row = DeliverySettings(merchant_id=merchant_id)
        db.add(row)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.commit()
    return _delivery_out(db, merchant_id)


@router.get("/steadfast", response_model=SteadfastOut)
def get_steadfast(
    from_district: str = Query(...),
    weight_g: int = Query(...),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    from_district = from_district.strip()
    if from_district not in DISTRICTS:
        raise HTTPException(status_code=422, detail=UNKNOWN_DISTRICT_DETAIL)
    if weight_g not in WEIGHTS:
        raise HTTPException(status_code=422, detail="Choose a weight from the list")
    lanes = lanes_for(from_district)
    saved = _saved_rates(db, from_district, weight_g)
    now = datetime.now(timezone.utc)
    fresh = all(lane in saved for lane in lanes) and all(
        now - saved[lane][1] < (REFRESH_MIN_AGE if refresh else RATE_MAX_AGE) for lane in lanes
    )
    if fresh:
        return _steadfast_out(
            from_district,
            weight_g,
            {lane: saved[lane][0] for lane in lanes},
            max(saved[lane][1] for lane in lanes),
            False,
        )

    # Never keep a database transaction open while waiting for Steadfast.
    db.rollback()
    try:
        rates = fetch_rates(from_district, weight_g)
        if not all(lane in rates for lane in lanes):
            raise SteadfastUnavailable("Missing lanes")
    except SteadfastUnavailable:
        if saved:
            return _steadfast_out(
                from_district,
                weight_g,
                {lane: saved[lane][0] for lane in saved},
                max(entry[1] for entry in saved.values()),
                True,
            )
        raise HTTPException(status_code=503, detail=UNAVAILABLE_DETAIL)

    fetched_at = datetime.now(timezone.utc)
    for lane in lanes:
        stmt = insert(CourierRate).values(
            courier=COURIER,
            from_district=from_district,
            weight_g=weight_g,
            lane=lane,
            charge=rates[lane],
            fetched_at=fetched_at,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_courier_rates_key",
            set_={"charge": stmt.excluded.charge, "fetched_at": stmt.excluded.fetched_at},
        )
        db.execute(stmt)
    db.commit()
    return _steadfast_out(
        from_district,
        weight_g,
        {lane: rates[lane] for lane in lanes},
        fetched_at,
        False,
    )


def quote_for(db: Session, merchant_id: int, district: str, subtotal: int) -> QuoteOut:
    district = district.strip()
    if district not in DISTRICTS:
        raise HTTPException(status_code=422, detail=UNKNOWN_DISTRICT_DETAIL)
    settings = _settings_dict(db.get(DeliverySettings, merchant_id))
    sender = settings["from_district"]
    lane = lane_of(sender, district)
    saved = _saved_rates(db, sender, settings["weight_g"]) if sender and lane else {}
    normal_fee, courier_cost = _district_fee(settings, saved, district)

    free = settings["free_over"] > 0 and subtotal >= settings["free_over"]
    fee = 0 if free else normal_fee
    days = settings["same_days"] if sender and district == sender else settings["other_days"]
    return QuoteOut(
        fee=fee,
        normal_fee=normal_fee,
        free=free,
        days=days,
        mode=settings["mode"],
        courier_cost=courier_cost,
    )


def district_fees(db: Session, merchant_id: int) -> dict[str, int]:
    """The normal delivery fee (before free delivery) for every district."""
    settings = _settings_dict(db.get(DeliverySettings, merchant_id))
    sender = settings["from_district"]
    saved = _saved_rates(db, sender, settings["weight_g"]) if sender else {}
    return {district: _district_fee(settings, saved, district)[0] for district in DISTRICTS}


def _district_fee(settings: dict, saved: dict, district: str) -> tuple[int, int | None]:
    """(normal fee, courier cost) for one district."""
    sender = settings["from_district"]
    lane = lane_of(sender, district)

    special = {
        item["district"]: item["fee"]
        for item in settings["special"]
        if isinstance(item, dict) and "district" in item and "fee" in item
    }
    if district in special:
        custom_fee = special[district]
    elif sender and district == sender:
        custom_fee = settings["same_fee"]
    else:
        custom_fee = settings["other_fee"]

    fix = settings["fixes"].get(lane) if lane else None
    saved_charge = saved[lane][0] if lane in saved else None
    courier_cost = fix if fix is not None else saved_charge

    if settings["mode"] == "steadfast":
        if fix is not None:
            normal_fee = fix
        elif saved_charge is not None:
            normal_fee = saved_charge
        else:
            normal_fee = custom_fee
    else:
        normal_fee = custom_fee

    return normal_fee, courier_cost


@router.get("/quote", response_model=QuoteOut)
def get_quote(
    district: str = Query(...),
    subtotal: int = Query(..., ge=0),
    db: Session = Depends(get_db),
    merchant_id: int = Depends(get_merchant_id),
):
    return quote_for(db, merchant_id, district, subtotal)
