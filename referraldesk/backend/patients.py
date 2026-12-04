"""Adding a patient by hand (from the New referral dialog).

Checks for an existing record with the same name and date of birth first, so the same person isn't
added twice. If an address is given, it is placed on the map (US Census Geocoder) so distance
matching works; otherwise the practice's default location is used.
"""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import InsurancePlan, Patient

router = APIRouter()


class NewPatientIn(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    date_of_birth: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    insurance_plan_id: Optional[str] = None
    address: Optional[str] = Field(None, max_length=200)


def _out(p: Patient) -> dict:
    plan = p.insurance_plan
    return {"id": p.id, "first_name": p.first_name, "last_name": p.last_name, "date_of_birth": p.date_of_birth,
            "insurance_plan": {"id": plan.id, "name": plan.name, "network_id": plan.network_id} if plan else None}


@router.post("/api/patients")
def create_patient(payload: NewPatientIn, db: Session = Depends(get_db)):
    first, last = payload.first_name.strip(), payload.last_name.strip()
    try:
        born = date.fromisoformat(payload.date_of_birth)
    except ValueError:
        raise HTTPException(status_code=400, detail="That date of birth isn't a real date")
    if born > date.today() or born.year < 1900:
        raise HTTPException(status_code=400, detail="Check the date of birth")
    same = [p for p in db.query(Patient).filter(Patient.date_of_birth == payload.date_of_birth).all()
            if p.first_name.lower() == first.lower() and p.last_name.lower() == last.lower()]
    if same:
        raise HTTPException(status_code=409, detail=f"{first} {last}, born {payload.date_of_birth}, is already a patient. Choose them from the list.")
    if payload.insurance_plan_id and not db.query(InsurancePlan).filter(InsurancePlan.id == payload.insurance_plan_id).first():
        raise HTTPException(status_code=400, detail="Unknown insurance plan")
    p = Patient(first_name=first, last_name=last, date_of_birth=payload.date_of_birth,
                insurance_plan_id=payload.insurance_plan_id or None)
    located = False
    if payload.address and re.search(r"\w", payload.address):
        import opendata
        coords = opendata.geocode(payload.address.strip())
        if coords:
            p.latitude, p.longitude = coords
            located = True
    db.add(p)
    db.commit()
    db.refresh(p)
    return {**_out(p), "located": located}
