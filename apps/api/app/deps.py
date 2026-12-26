import re
from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import ShopMember, User, UserSession
from .security import hash_token

DEFAULT_MERCHANT_ID = 1
SESSION_COOKIE = "dk_session"
MAX_INT32 = 2_147_483_647


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Please log in")
    user = db.execute(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(UserSession.token_hash == hash_token(token))
        .where(UserSession.expires_at > datetime.now(timezone.utc))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in")
    return user


def get_merchant_id(
    user: User = Depends(get_current_user),
    x_shop_id: str | None = Header(default=None, alias="X-Shop-Id"),
    db: Session = Depends(get_db),
) -> int:
    """Current shop for the request: the X-Shop-Id header must be a shop this account belongs to."""
    raw = (x_shop_id or "").strip()
    if not re.fullmatch(r"[0-9]{1,10}", raw):
        raise HTTPException(status_code=400, detail="Choose a shop first")
    shop_id = int(raw)
    if shop_id < 1 or shop_id > MAX_INT32:
        raise HTTPException(status_code=400, detail="Choose a shop first")
    member = db.scalar(
        select(ShopMember).where(
            ShopMember.user_id == user.id,
            ShopMember.merchant_id == shop_id,
        )
    )
    if member is None:
        raise HTTPException(status_code=403, detail="You can't open this shop")
    return shop_id
