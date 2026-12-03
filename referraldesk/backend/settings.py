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
    # AI: each client can use their own Claude API key (never sent back to the browser).
    "anthropic_api_key": "",
    "ai_model": os.getenv("AI_MODEL", "claude-sonnet-5-5"),
    "assistant_auto_apply": True,      # the assistant carries out changes straight away
}
SECRET_KEYS = ("anthropic_api_key",)
AI_MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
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
    anthropic_api_key: str | None = Field(None, max_length=300)   # "" removes it
    ai_model: str | None = None
    assistant_auto_apply: bool | None = None


def redacted(s: dict) -> dict:
    """Settings for the browser: secrets replaced by whether they are set and their last characters."""
    out = {k: v for k, v in s.items() if k not in SECRET_KEYS}
    key = s.get("anthropic_api_key") or ""
    env_key = bool(os.getenv("ANTHROPIC_API_KEY"))
    out["anthropic_key_set"] = bool(key)
    out["anthropic_key_hint"] = f"…{key[-4:]}" if len(key) >= 8 else ""
    out["anthropic_key_from_server"] = env_key and not key
    out["ai_models"] = AI_MODELS
    return out


@router.get("/api/settings")
def read_settings(db: Session = Depends(get_db)):
    return redacted(get_settings(db))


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
    if "ai_model" in data and data["ai_model"] not in AI_MODELS:
        raise HTTPException(status_code=400, detail="Choose one of: " + ", ".join(AI_MODELS))
    if data.get("anthropic_api_key"):
        data["anthropic_api_key"] = data["anthropic_api_key"].strip()
        if not data["anthropic_api_key"].startswith("sk-ant-"):
            raise HTTPException(status_code=400, detail="That doesn't look like a Claude API key (they start with sk-ant-)")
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
    return redacted(get_settings(db))


@router.post("/api/settings/test-ai")
async def test_ai(_: dict = Depends(_admin)):
    """Checks the saved key with a tiny request, so the admin knows it works before relying on it."""
    import ai
    if ai.provider() == "rules":
        return {"ok": False, "detail": "No Claude API key is saved yet."}
    try:
        r = await ai.llm_call("Reply with the single word OK.", [{"role": "user", "content": "Are you there?"}], max_tokens=5)
        return {"ok": True, "model": r.get("model") or ai.model(), "reply": ai._text_of(r)}
    except ai.AIUnavailable as e:
        return {"ok": False, "detail": str(e)}


def public_branding() -> dict:
    s = get_settings()
    return {k: s[k] for k in PUBLIC_KEYS}
