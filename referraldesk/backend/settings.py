"""Per-client settings: branding for the public pages and how much is automated.

Each client (practice, hospital, network) sets these once from the Settings screen, so the same
product can be sold and deployed for many clients without code changes. Values are stored as JSON in
the app_settings table; anything not set falls back to the defaults below (or an env var).
"""
import json
import os
import re
import time

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from models import AppSetting

router = APIRouter()

DEFAULTS = {
    "org_name": os.getenv("ORG_NAME", "ReferralDesk Specialty Network"),
    "brand_color": "#1b5fc1",
    "logo_url": "",
    "form_intro": "For referring clinicians, and for patients who want to see one of our specialists.",
    "emergency_notice": "This form is not for emergencies. If this is a medical emergency, call 911.",
    "contact_phone": "",
    "review_time": "one business day",
    "auto_create": os.getenv("AUTO_CREATE", "true").lower() == "true",
    "auto_create_threshold": float(os.getenv("AUTO_CREATE_THRESHOLD", "0.85")),
    "public_auto_create": os.getenv("PUBLIC_AUTO_CREATE", "true").lower() == "true",
}
PUBLIC_KEYS = ("org_name", "brand_color", "logo_url", "form_intro", "emergency_notice", "contact_phone", "review_time")

_cache = {"at": 0.0, "value": None}


def get_settings(db: Session | None = None) -> dict:
    """Current settings, cached for a few seconds (every pod reads the same table)."""
    if _cache["value"] is not None and time.time() - _cache["at"] < 5:
        return _cache["value"]
    own = db is None
    db = db or SessionLocal()
    try:
        out = dict(DEFAULTS)
        try:
            for row in db.query(AppSetting).all():
                if row.key in DEFAULTS and row.value is not None:
                    out[row.key] = json.loads(row.value)
        except Exception:
            db.rollback()  # table not created yet: use defaults
    finally:
        if own:
            db.close()
    _cache.update(at=time.time(), value=out)
    return out


def clear_cache():
    _cache.update(at=0.0, value=None)


class SettingsIn(BaseModel):
    org_name: str | None = Field(None, min_length=2, max_length=120)
    brand_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo_url: str | None = Field(None, max_length=500)
    form_intro: str | None = Field(None, max_length=400)
    emergency_notice: str | None = Field(None, max_length=300)
    contact_phone: str | None = Field(None, max_length=40)
    review_time: str | None = Field(None, max_length=60)
    auto_create: bool | None = None
    auto_create_threshold: float | None = Field(None, ge=0.5, le=1.0)
    public_auto_create: bool | None = None


@router.get("/api/settings")
def read_settings(db: Session = Depends(get_db)):
    return get_settings(db)


def _admin(request: Request) -> dict:
    u = getattr(request.state, "user", None)
    if not u:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    if u["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can change settings")
    return u


@router.put("/api/settings")
def write_settings(payload: SettingsIn, _: dict = Depends(_admin), db: Session = Depends(get_db)):
    data = payload.model_dump(exclude_none=True)
    if "logo_url" in data and data["logo_url"] and not re.match(r"^https://", data["logo_url"]):
        raise HTTPException(status_code=400, detail="The logo address must start with https://")
    for k, v in data.items():
        row = db.query(AppSetting).filter(AppSetting.key == k).first()
        if not row:
            row = AppSetting(key=k)
            db.add(row)
        row.value = json.dumps(v)
        row.updated_at = datetime.utcnow()
    db.commit()
    clear_cache()
    return get_settings(db)


def public_branding() -> dict:
    s = get_settings()
    return {k: s[k] for k in PUBLIC_KEYS}
