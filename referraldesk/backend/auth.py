"""Sign-in for coordinators.

* Passwords: salted scrypt. Sessions: a random cookie (HttpOnly, SameSite=Lax); only its SHA-256 is stored.
* Every /api route needs a signed-in user except the ones people outside the office use
  (public form, tracking, partner API, inbound webhooks) and health/version checks.
* Create account: /api/auth/register lets anyone make a coordinator account from the sign-in page
  (the very first account becomes the admin). Set ALLOW_SIGNUP=false to turn this off and
  only let an admin add people.
* First run: when there are no users, /api/auth/setup creates the first admin. If
  SETUP_CODE_SHA256 is set (it is on the deployed site), the setup code whose SHA-256 matches
  must be given, so nobody else can claim the site first.
"""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from external_intake import _client_ip, _rate_limit
from models import User, UserSession

router = APIRouter()

COOKIE = "rd_session"
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "7"))
PUBLIC_PREFIXES = ("/api/public/", "/api/partner/", "/api/inbound/", "/api/auth/state", "/api/auth/login",
                   "/api/auth/setup", "/api/auth/register", "/api/auth/logout")


def signup_open() -> bool:
    return os.getenv("ALLOW_SIGNUP", "true").strip().lower() not in ("0", "false", "no", "off")
PUBLIC_EXACT = {"/api/health", "/api/version"}


# ------------------------------------------------------------------ passwords and sessions

def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def _token_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def start_session(db: Session, user: User, request: Request, response: Response):
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id,
                       expires_at=datetime.utcnow() + timedelta(days=SESSION_DAYS)))
    user.last_login_at = datetime.utcnow()
    db.commit()
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=secure, path="/")


def user_from_request(db: Session, request: Request) -> Optional[User]:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    s = db.query(UserSession).filter(UserSession.token_hash == _token_hash(token)).first()
    if not s or s.expires_at < datetime.utcnow() or not s.user.active:
        return None
    return s.user


def is_public_path(path: str) -> bool:
    return (not path.startswith("/api/")) or path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


async def require_login_middleware(request: Request, call_next):
    """Blocks internal API routes for anyone not signed in."""
    if request.method == "OPTIONS" or is_public_path(request.url.path):
        return await call_next(request)
    db = SessionLocal()
    try:
        user = user_from_request(db, request)
        if not user:
            return JSONResponse({"detail": "Sign in to continue"}, status_code=401)
        request.state.user = {"id": user.id, "name": user.name, "email": user.email, "role": user.role}
    finally:
        db.close()
    return await call_next(request)


def current_user(request: Request) -> dict:
    u = getattr(request.state, "user", None)
    if not u:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    return u


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can do this")
    return user


def _user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "active": bool(u.active),
            "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None}


# ------------------------------------------------------------------ endpoints

class SetupIn(BaseModel):
    setup_code: Optional[str] = None
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=10, max_length=200)


class RegisterIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=10, max_length=200)


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=10, max_length=200)


class NewUserIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=10, max_length=200)
    role: str = Field("coordinator", pattern="^(admin|coordinator)$")


class UserPatch(BaseModel):
    active: Optional[bool] = None
    role: Optional[str] = Field(None, pattern="^(admin|coordinator)$")


@router.get("/api/auth/state")
def auth_state(request: Request, db: Session = Depends(get_db)):
    needs_setup = db.query(User).count() == 0
    u = user_from_request(db, request)
    return {"needs_setup": needs_setup, "setup_code_required": bool(os.getenv("SETUP_CODE_SHA256")),
            "signup_open": signup_open(), "user": _user_out(u) if u else None}


@router.post("/api/auth/setup")
def setup(payload: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _rate_limit(f"setup:{_client_ip(request)}", 10, 900)
    if db.query(User).count() > 0:
        raise HTTPException(status_code=409, detail="This site is already set up. Sign in instead.")
    expected = os.getenv("SETUP_CODE_SHA256")
    if expected:
        given = hashlib.sha256((payload.setup_code or "").strip().encode()).hexdigest()
        if not hmac.compare_digest(given, expected.strip().lower()):
            raise HTTPException(status_code=403, detail="That setup code is not right")
    u = User(email=payload.email.strip().lower(), name=payload.name.strip(),
             password_hash=hash_password(payload.password), role="admin", active=True)
    db.add(u)
    db.commit()
    start_session(db, u, request, response)
    return _user_out(u)


@router.post("/api/auth/register")
def register(payload: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Create your own account from the sign-in page. The first account on the site becomes the admin."""
    if not signup_open():
        raise HTTPException(status_code=403, detail="New accounts are switched off here. Ask your admin to add you.")
    _rate_limit(f"register:{_client_ip(request)}", 10, 900)
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with that email already exists. Sign in instead.")
    first = db.query(User).count() == 0
    if first and os.getenv("SETUP_CODE_SHA256"):
        raise HTTPException(status_code=403, detail="This site needs its setup code for the first account.")
    u = User(email=email, name=payload.name.strip(), password_hash=hash_password(payload.password),
             role="admin" if first else "coordinator", active=True)
    db.add(u)
    db.commit()
    start_session(db, u, request, response)
    return _user_out(u)


@router.post("/api/auth/login")
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    _rate_limit(f"login:{_client_ip(request)}:{email}", 10, 900)
    u = db.query(User).filter(User.email == email).first()
    if not u or not u.active or not verify_password(payload.password, u.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is not right")
    start_session(db, u, request, response)
    return _user_out(u)


@router.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        db.query(UserSession).filter(UserSession.token_hash == _token_hash(token)).delete()
        db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return user


@router.post("/api/auth/password")
def change_password(payload: PasswordIn, request: Request, user: dict = Depends(current_user),
                    db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user["id"]).first()
    if not verify_password(payload.current_password, u.password_hash):
        raise HTTPException(status_code=400, detail="Your current password is not right")
    u.password_hash = hash_password(payload.new_password)
    # sign out other browsers
    current = _token_hash(request.cookies.get(COOKIE, ""))
    db.query(UserSession).filter(UserSession.user_id == u.id, UserSession.token_hash != current).delete()
    db.commit()
    return {"ok": True}


@router.get("/api/auth/users")
def list_users(_: dict = Depends(current_user), db: Session = Depends(get_db)):
    return [_user_out(u) for u in db.query(User).order_by(User.created_at).all()]


@router.post("/api/auth/users")
def add_user(payload: NewUserIn, _: dict = Depends(require_admin), db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Someone with that email already has an account")
    u = User(email=email, name=payload.name.strip(), password_hash=hash_password(payload.password),
             role=payload.role, active=True)
    db.add(u)
    db.commit()
    return _user_out(u)


@router.patch("/api/auth/users/{user_id}")
def update_user(user_id: str, payload: UserPatch, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if u.id == admin["id"] and (payload.active is False or payload.role == "coordinator"):
        raise HTTPException(status_code=400, detail="You can't remove your own admin access")
    if payload.active is not None:
        u.active = payload.active
        if not payload.active:
            db.query(UserSession).filter(UserSession.user_id == u.id).delete()
    if payload.role:
        u.role = payload.role
    db.commit()
    return _user_out(u)
