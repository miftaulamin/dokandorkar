from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import SESSION_COOKIE, get_current_user
from ..models import (
    LoginFailure,
    Merchant,
    PasswordLink,
    ShopMember,
    User,
    UserSession,
)
from ..schemas import (
    AuthShopOut,
    AuthUserOut,
    LoginIn,
    MeOut,
    PasswordChangeIn,
    PasswordIn,
    PasswordLinkInfo,
    ShopCreateIn,
    SignupIn,
    slugify,
)
from ..security import DUMMY_HASH, hash_password, hash_token, new_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOGIN_TAKEN = "This mobile number or email already has an account. Log in instead."
LOGIN_WRONG = "The mobile number, email or password is wrong"
TOO_MANY = "Too many tries. Wait 15 minutes and try again."
LINK_EXPIRED = "This link has expired. Ask for a new one."
WRONG_CURRENT = "Your current password is wrong"
MAX_SHOPS = 20
SESSION_DAYS = 30
SESSION_SECONDS = SESSION_DAYS * 24 * 60 * 60


def _secure_cookie() -> bool:
    return settings.app_env != "development"


def _client_ip(request: Request) -> str:
    host = request.client.host if request.client and request.client.host else ""
    return host[:64]


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_secure_cookie(),
    )


def _new_session(db: Session, user: User, now: datetime) -> str:
    db.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id, UserSession.expires_at <= now
        )
    )
    token = new_token()
    db.add(
        UserSession(
            token_hash=hash_token(token),
            user_id=user.id,
            created_at=now,
            expires_at=now + timedelta(days=SESSION_DAYS),
        )
    )
    return token


def _auth_user(user: User) -> AuthUserOut:
    return AuthUserOut(id=user.id, name=user.name, login=user.phone or user.email or "")


def _me(db: Session, user: User) -> MeOut:
    shops = db.scalars(
        select(Merchant)
        .join(ShopMember, ShopMember.merchant_id == Merchant.id)
        .where(ShopMember.user_id == user.id)
        .order_by(Merchant.id)
    ).all()
    return MeOut(
        user=_auth_user(user),
        shops=[AuthShopOut.model_validate(shop) for shop in shops],
    )


def _login_cond(login_value: str):
    if "@" in login_value:
        return User.email == login_value
    return User.phone == login_value


def _user_by_login(db: Session, login_value: str) -> User | None:
    return db.scalar(select(User).where(_login_cond(login_value)))


def _check_throttle(db: Session, login_value: str, ip: str, now: datetime) -> None:
    db.execute(delete(LoginFailure).where(LoginFailure.created_at < now - timedelta(days=1)))
    cutoff = now - timedelta(minutes=15)
    row = db.execute(
        select(
            func.count().filter(LoginFailure.ip == ip),
            func.count(),
        ).where(LoginFailure.login == login_value, LoginFailure.created_at >= cutoff)
    ).one()
    if (row[0] or 0) >= 5 or (row[1] or 0) >= 50:
        db.commit()
        raise HTTPException(status_code=429, detail=TOO_MANY)


def _add_failure(db: Session, login_value: str, ip: str, now: datetime) -> None:
    db.add(LoginFailure(login=login_value, ip=ip, created_at=now))
    db.commit()


def _shop_slug_base(name: str) -> str:
    base = slugify(name, "shop")[:60].strip("-")
    return base or "shop"


def _unique_shop_slug(db: Session, name: str) -> str:
    base = _shop_slug_base(name)
    slug, n = base, 2
    while db.scalar(select(Merchant.id).where(Merchant.slug == slug)) is not None:
        slug = f"{base}-{n}"
        n += 1
    return slug


def _valid_link(db: Session, token: str) -> tuple[PasswordLink, User]:
    now = datetime.now(timezone.utc)
    row = db.execute(
        select(PasswordLink, User)
        .join(User, User.id == PasswordLink.user_id)
        .where(PasswordLink.token_hash == hash_token(token))
        .where(PasswordLink.expires_at > now)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail=LINK_EXPIRED)
    return row


@router.post("/signup", response_model=MeOut, status_code=201)
def signup(
    payload: SignupIn,
    response: Response,
    db: Session = Depends(get_db),
):
    is_email = "@" in payload.login
    email = payload.login if is_email else None
    phone = None if is_email else payload.login
    cond = _login_cond(payload.login)
    if db.scalar(select(User.id).where(cond)) is not None:
        raise HTTPException(status_code=409, detail=LOGIN_TAKEN)

    password_hash = hash_password(payload.password)
    now = datetime.now(timezone.utc)
    for _ in range(5):
        user = User(name=payload.name, email=email, phone=phone, password_hash=password_hash)
        shop = Merchant(
            name=payload.shop_name,
            slug=_unique_shop_slug(db, payload.shop_name),
            business_type=payload.business_type,
        )
        try:
            db.add(user)
            db.add(shop)
            db.flush()
            db.add(ShopMember(user_id=user.id, merchant_id=shop.id, role="owner"))
            token = _new_session(db, user, now)
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.scalar(select(User.id).where(cond)) is not None:
                raise HTTPException(status_code=409, detail=LOGIN_TAKEN)
            continue
        db.refresh(user)
        _set_session_cookie(response, token)
        return _me(db, user)
    raise HTTPException(status_code=409, detail="This shop address is busy. Try again.")


@router.post("/login", response_model=MeOut)
def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    ip = _client_ip(request)
    _check_throttle(db, payload.login, ip, now)
    user = _user_by_login(db, payload.login)
    if user is None or not user.password_hash:
        verify_password(payload.password, DUMMY_HASH)
        ok = False
    else:
        ok = verify_password(payload.password, user.password_hash)
    if not ok:
        _add_failure(db, payload.login, ip, now)
        raise HTTPException(status_code=401, detail=LOGIN_WRONG)
    db.execute(
        delete(LoginFailure).where(
            LoginFailure.login == payload.login, LoginFailure.ip == ip
        )
    )
    token = _new_session(db, user, now)
    db.commit()
    _set_session_cookie(response, token)
    return _me(db, user)


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_secure_cookie(),
    )
    return response


@router.get("/me", response_model=MeOut)
def me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _me(db, user)


@router.post("/shops", response_model=AuthShopOut, status_code=201)
def create_shop(
    payload: ShopCreateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = (
        db.scalar(
            select(func.count())
            .select_from(ShopMember)
            .where(ShopMember.user_id == user.id)
        )
        or 0
    )
    if count >= MAX_SHOPS:
        raise HTTPException(status_code=409, detail="You can have up to 20 shops.")
    for _ in range(5):
        shop = Merchant(
            name=payload.name,
            slug=_unique_shop_slug(db, payload.name),
            business_type=payload.business_type,
        )
        try:
            db.add(shop)
            db.flush()
            db.add(ShopMember(user_id=user.id, merchant_id=shop.id, role="owner"))
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        db.refresh(shop)
        return AuthShopOut.model_validate(shop)
    raise HTTPException(status_code=409, detail="This shop address is busy. Try again.")


@router.post("/password", status_code=204)
def change_password(
    payload: PasswordChangeIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    ip = _client_ip(request)
    login_value = user.phone or user.email or ""
    _check_throttle(db, login_value, ip, now)
    if not user.password_hash or not verify_password(payload.current, user.password_hash):
        _add_failure(db, login_value, ip, now)
        raise HTTPException(status_code=400, detail=WRONG_CURRENT)
    db.execute(
        delete(LoginFailure).where(
            LoginFailure.login == login_value, LoginFailure.ip == ip
        )
    )
    user.password_hash = hash_password(payload.password)
    current_hash = hash_token(request.cookies.get(SESSION_COOKIE) or "")
    db.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.token_hash != current_hash,
        )
    )
    db.commit()
    return Response(status_code=204)


@router.get("/password-link/{token}", response_model=PasswordLinkInfo)
def get_password_link(token: str, db: Session = Depends(get_db)):
    link, user = _valid_link(db, token)
    return PasswordLinkInfo(name=user.name, login=user.phone or user.email or "")


@router.post("/password-link/{token}", response_model=MeOut)
def use_password_link(
    token: str,
    payload: PasswordIn,
    response: Response,
    db: Session = Depends(get_db),
):
    link, user = _valid_link(db, token)
    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(payload.password)
    db.execute(delete(PasswordLink).where(PasswordLink.user_id == user.id))
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    session_token = new_token()
    db.add(
        UserSession(
            token_hash=hash_token(session_token),
            user_id=user.id,
            created_at=now,
            expires_at=now + timedelta(days=SESSION_DAYS),
        )
    )
    db.commit()
    _set_session_cookie(response, session_token)
    return _me(db, user)
