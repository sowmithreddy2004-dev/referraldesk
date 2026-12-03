"""Free, real-time public data sources.

  * NPPES NPI Registry (CMS)  - every licensed US provider, searchable by specialty and place.
    Used to find real specialists and add them to the provider directory.
    https://npiregistry.cms.hhs.gov/api-page
  * US Census Geocoder        - turns a provider's address into map coordinates for distance matching.
    https://geocoding.geo.census.gov/
  * NLM Clinical Tables       - ICD-10-CM diagnosis codes, searchable by words.
    https://clinicaltables.nlm.nih.gov/

All three are open, need no key, and are called live from the backend.
"""
import re
from datetime import datetime
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import InsurancePlan, Provider, ProviderCapacity, ProviderProfile, Referral, ReferralStatus

router = APIRouter()

NPI_URL = "https://npiregistry.cms.hhs.gov/api/"
GEOCODE_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
ICD_URL = "https://clinicaltables.nlm.nih.gov/api/icd10cm/v3/search"

# Our specialty names -> the taxonomy wording NPPES uses.
TAXONOMY = {
    "Cardiology": "Cardiovascular Disease",
    "Dermatology": "Dermatology",
    "Orthopedics": "Orthopaedic Surgery",
    "Endocrinology": "Endocrinology, Diabetes & Metabolism",
}


# ------------------------------------------------------------------ outbound calls (replaced in tests)

def _get(url: str, params: dict) -> dict | list:
    try:
        r = httpx.get(url, params=params, timeout=12.0, headers={"User-Agent": "ReferralDesk/1.0"})
        r.raise_for_status()
        return r.json()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The public data service didn't answer ({type(e).__name__}). Try again.")


def npi_search(params: dict) -> dict:
    return _get(NPI_URL, {"version": "2.1", **params})


def geocode(address: str) -> tuple[float, float] | None:
    try:
        data = _get(GEOCODE_URL, {"address": address, "benchmark": "Public_AR_Current", "format": "json"})
        m = data["result"]["addressMatches"]
        if m:
            return float(m[0]["coordinates"]["y"]), float(m[0]["coordinates"]["x"])
    except Exception:
        pass
    return None


def icd_search(terms: str) -> list:
    return _get(ICD_URL, {"sf": "code,name", "terms": terms, "maxList": 8})


# ------------------------------------------------------------------ shaping NPI records

def _title(s: str | None) -> str:
    return " ".join(w.capitalize() if len(w) > 2 else w for w in (s or "").lower().split())


def _npi_out(rec: dict) -> dict:
    basic = rec.get("basic", {})
    is_org = rec.get("enumeration_type") == "NPI-2"
    if is_org:
        name = _title(basic.get("organization_name"))
        credential = basic.get("authorized_official_credential")
    else:
        name = " ".join(x for x in (_title(basic.get("first_name")), _title(basic.get("last_name"))) if x)
        credential = basic.get("credential")
        if credential and "MD" in credential.replace(".", "").upper():
            name = f"Dr. {name}"
    loc = next((a for a in rec.get("addresses", []) if a.get("address_purpose") == "LOCATION"),
               (rec.get("addresses") or [{}])[0])
    zip5 = (loc.get("postal_code") or "")[:5]
    address = ", ".join(x for x in (_title(loc.get("address_1")), _title(loc.get("city")), loc.get("state"), zip5) if x)
    tax = next((t for t in rec.get("taxonomies", []) if t.get("primary")), (rec.get("taxonomies") or [{}])[0])
    phone = loc.get("telephone_number")
    return {"npi": str(rec.get("number")), "name": name or "Unnamed", "organization": is_org,
            "credential": credential, "address": address, "phone": phone, "taxonomy": tax.get("desc")}


# ------------------------------------------------------------------ endpoints

class NpiSearchIn(BaseModel):
    specialty: str
    city: Optional[str] = Field(None, max_length=60)
    state: Optional[str] = Field(None, max_length=2)
    postal_code: Optional[str] = Field(None, max_length=10)
    name: Optional[str] = Field(None, max_length=60)
    people_only: bool = True


@router.post("/api/opendata/npi-search")
def search_npi(payload: NpiSearchIn, db: Session = Depends(get_db)):
    if payload.specialty not in TAXONOMY:
        raise HTTPException(status_code=400, detail="Choose one of: " + ", ".join(TAXONOMY))
    if not (payload.postal_code or payload.city or payload.state):
        raise HTTPException(status_code=400, detail="Give a ZIP code, or a city and state")
    params = {"taxonomy_description": TAXONOMY[payload.specialty], "limit": 25}
    if payload.postal_code:
        params["postal_code"] = re.sub(r"\D", "", payload.postal_code)[:5] + "*"
    if payload.city:
        params["city"] = payload.city.strip()
    if payload.state:
        params["state"] = payload.state.strip().upper()
    if payload.people_only:
        params["enumeration_type"] = "NPI-1"
    if payload.name:
        params["last_name"] = payload.name.strip() + "*"
    data = npi_search(params)
    if isinstance(data, dict) and data.get("Errors"):
        raise HTTPException(status_code=400, detail="; ".join(e.get("description", "") for e in data["Errors"]))
    have = {p.npi for p in db.query(ProviderProfile).all() if p.npi}
    results = [{**_npi_out(r), "in_directory": str(r.get("number")) in have} for r in (data.get("results") or [])]
    return {"count": len(results), "results": results, "source": "NPPES NPI Registry (CMS)",
            "searched_at": datetime.utcnow().isoformat() + "Z"}


class ImportIn(BaseModel):
    npi: str = Field(..., pattern=r"^\d{10}$")
    specialty: str
    network_ids: list[str] = []
    availability_score: int = Field(5, ge=0, le=10)


@router.post("/api/opendata/import-provider")
def import_provider(payload: ImportIn, db: Session = Depends(get_db)):
    if payload.specialty not in TAXONOMY:
        raise HTTPException(status_code=400, detail="Unknown specialty")
    if db.query(ProviderProfile).filter(ProviderProfile.npi == payload.npi).first():
        raise HTTPException(status_code=409, detail="That provider is already in your directory")
    data = npi_search({"number": payload.npi})
    recs = data.get("results") or []
    if not recs:
        raise HTTPException(status_code=404, detail="No provider with that NPI")
    info = _npi_out(recs[0])
    coords = geocode(info["address"]) if info["address"] else None
    lat, lon = coords or (29.7604, -95.3698)
    valid = {p.network_id for p in db.query(InsurancePlan).all()}
    nets = [n for n in payload.network_ids if n in valid]
    prov = Provider(name=info["name"], specialty=payload.specialty, network_ids=",".join(nets) or "NONE",
                    latitude=lat, longitude=lon, availability_score=payload.availability_score)
    db.add(prov)
    db.flush()
    db.add(ProviderProfile(provider_id=prov.id, npi=info["npi"], credential=info["credential"], address=info["address"],
                           phone=info["phone"], taxonomy=info["taxonomy"], source="npi_registry"))
    db.commit()
    return {**_provider_out(db, prov), "located": bool(coords)}


def _provider_out(db: Session, p: Provider) -> dict:
    prof = db.query(ProviderProfile).filter(ProviderProfile.provider_id == p.id).first()
    active = db.query(Referral).filter(Referral.matched_provider_id == p.id,
                                       Referral.status != ReferralStatus.COMPLETED).count()
    cap = db.query(ProviderCapacity).filter(ProviderCapacity.provider_id == p.id).first()
    return {"id": p.id, "name": p.name, "specialty": p.specialty,
            "wait_days": cap.wait_days if cap else None, "accepts_new": bool(cap.accepts_new) if cap else True,
            "languages": cap.languages if cap else None, "gender": cap.gender if cap else None,
            "telehealth": bool(cap.telehealth) if cap else False,
            "network_ids": [n for n in p.network_ids.split(",") if n and n != "NONE"],
            "availability_score": p.availability_score, "active_referrals": active,
            "npi": prof.npi if prof else None, "address": prof.address if prof else None,
            "phone": prof.phone if prof else None, "source": prof.source if prof else "seed"}


@router.get("/api/provider-directory")
def provider_directory(db: Session = Depends(get_db)):
    plans = db.query(InsurancePlan).all()
    return {"providers": [_provider_out(db, p) for p in db.query(Provider).order_by(Provider.specialty, Provider.name).all()],
            "networks": sorted({(pl.network_id, pl.name) for pl in plans}), "specialties": list(TAXONOMY)}


class ProviderPatch(BaseModel):
    network_ids: Optional[list[str]] = None
    availability_score: Optional[int] = Field(None, ge=0, le=10)
    wait_days: Optional[int] = Field(None, ge=0, le=365)
    clear_wait: bool = False
    accepts_new: Optional[bool] = None
    languages: Optional[str] = Field(None, max_length=120)
    gender: Optional[str] = Field(None, pattern="^(female|male|other|)$")
    telehealth: Optional[bool] = None


@router.patch("/api/provider-directory/{provider_id}")
def update_provider(provider_id: str, payload: ProviderPatch, db: Session = Depends(get_db)):
    p = db.query(Provider).filter(Provider.id == provider_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Provider not found")
    if payload.network_ids is not None:
        valid = {pl.network_id for pl in db.query(InsurancePlan).all()}
        p.network_ids = ",".join(n for n in payload.network_ids if n in valid) or "NONE"
    if payload.availability_score is not None:
        p.availability_score = payload.availability_score
    capf = ("wait_days", "accepts_new", "languages", "gender", "telehealth")
    if any(getattr(payload, f) is not None for f in capf) or payload.clear_wait:
        cap = db.query(ProviderCapacity).filter(ProviderCapacity.provider_id == p.id).first()
        if not cap:
            cap = ProviderCapacity(provider_id=p.id, accepts_new=True, telehealth=False)
            db.add(cap)
        if payload.clear_wait:
            cap.wait_days = None
        for f in capf:
            v = getattr(payload, f)
            if v is not None:
                setattr(cap, f, (v.strip() or None) if isinstance(v, str) else v)
        cap.updated_at = datetime.utcnow()
    db.commit()
    return _provider_out(db, p)


@router.get("/api/opendata/icd10")
def icd10(q: str):
    q = q.strip()
    if len(q) < 2:
        return {"results": []}
    data = icd_search(q[:80])
    rows = data[3] if isinstance(data, list) and len(data) > 3 and data[3] else []
    return {"results": [{"code": r[0], "name": r[1]} for r in rows], "source": "NLM Clinical Tables (ICD-10-CM)"}
