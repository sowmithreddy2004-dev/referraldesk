"""Inbox (multi-channel intake), AI triage, chatbot and match-explanation endpoints."""
import csv
import io
import json
import random
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload

import ai
from database import engine, get_db
from matching import explain_providers
from models import InboxMessage, Patient, Referral, ReferralEvent
from referral_service import create_referral_record

router = APIRouter()

SOURCES = ["fax", "email", "portal", "phone", "ehr_fhir", "csv", "chat", "web_form", "partner_api", "sms"]


def ensure_inbox_schema():
    """Create the inbox table if it is missing (idempotent). Alembic 0002 does the same for
    environments that run migrations; whichever runs first wins and the other is a no-op."""
    InboxMessage.__table__.create(bind=engine, checkfirst=True)
    from models import ReferralPartner, ExternalSubmission, User, UserSession, ChatAction
    for model in (ReferralPartner, ExternalSubmission, User, UserSession, ChatAction):
        model.__table__.create(bind=engine, checkfirst=True)


# ------------------------------------------------------------------ schemas

class IngestIn(BaseModel):
    source: str
    body: str
    sender: Optional[str] = None
    subject: Optional[str] = None


class ApproveIn(BaseModel):
    patient_id: Optional[str] = None
    specialty: Optional[str] = None
    urgency: Optional[str] = None


def _out(m: InboxMessage) -> dict:
    extra = json.loads(m.extracted) if m.extracted else {}
    return {
        "id": m.id, "source": m.source, "sender": m.sender, "subject": m.subject, "body": m.body,
        "received_at": m.received_at.isoformat() + "Z", "status": m.status, "urgency": m.urgency,
        "specialty": m.specialty, "confidence": m.confidence, "ai_mode": m.ai_mode,
        "patient_id": m.patient_id,
        "patient_name": f"{m.patient.first_name} {m.patient.last_name}" if m.patient else None,
        "referral_id": m.referral_id,
        "handled_at": m.handled_at.isoformat() + "Z" if m.handled_at else None,
        "summary": extra.get("summary"), "missing": extra.get("missing", []),
        "flags": extra.get("flags", []), "duplicate_of": extra.get("duplicate_of"),
        "matched_by": extra.get("patient_matched_by"),
        "submitter": _submitter(m),
    }


def _submitter(m: InboxMessage):
    sub = m.submission
    if not sub:
        return None
    return {"type": sub.submitter_type, "name": sub.submitter_name, "org": sub.submitter_org,
            "email": sub.submitter_email, "phone": sub.submitter_phone,
            "partner": sub.partner.name if sub.partner else None, "tracking_id": sub.id,
            "patient": ({"first_name": sub.patient_first_name, "last_name": sub.patient_last_name,
                         "date_of_birth": sub.patient_dob} if sub.patient_first_name else None)}


# ------------------------------------------------------------------ core intake

async def process_message(db: Session, msg: InboxMessage, allow_auto=True,
                          review_reason: str | None = None) -> InboxMessage:
    """Triage one stored message and, if safe, turn it into a referral automatically.
    allow_auto: True, False (always leave it for a coordinator), or a function
    result -> (ok, reason) for channels that need an extra check, such as the public form."""
    result = await ai.triage(db, f"{msg.subject or ''}\n{msg.body}")
    msg.patient_id = result["patient_id"]
    msg.specialty = result["specialty"]
    msg.urgency = result["urgency"]
    msg.confidence = result["confidence"]
    msg.ai_mode = result["ai_mode"]
    msg.status = ai.decide(result)
    if msg.status == "Auto-created":
        ok, reason = allow_auto(result) if callable(allow_auto) else (bool(allow_auto), review_reason)
        if not ok:
            msg.status = "Needs review"
            result["flags"].append(reason or "Unverified outside sender: review before creating")
    msg.extracted = json.dumps({k: result[k] for k in
                                ("summary", "missing", "flags", "duplicate_of", "patient_matched_by")})
    db.add(msg)
    db.commit()

    if msg.status == "Auto-created":
        patient = db.query(Patient).filter(Patient.id == msg.patient_id).first()
        note = f"[{msg.source}] {result['summary']}" + (f" (urgency: {msg.urgency})" if msg.urgency != "Routine" else "")
        ref = await create_referral_record(db, patient, msg.specialty, note, origin=f"{msg.source} intake (auto)")
        msg.referral_id = ref.id
        msg.handled_at = datetime.utcnow()
        db.commit()
    db.refresh(msg)
    return msg


async def ingest(db: Session, source: str, body: str, sender=None, subject=None,
                 allow_auto=True, review_reason: str | None = None) -> InboxMessage:
    if source not in SOURCES:
        raise HTTPException(status_code=400, detail=f"source must be one of {SOURCES}")
    if not body or not body.strip():
        raise HTTPException(status_code=400, detail="body is required")
    msg = InboxMessage(source=source, sender=sender, subject=subject, body=body.strip()[:8000],
                       status="New", received_at=datetime.utcnow())
    db.add(msg)
    db.commit()
    return await process_message(db, msg, allow_auto=allow_auto, review_reason=review_reason)


# ------------------------------------------------------------------ inbox endpoints

@router.get("/api/inbox")
def list_inbox(status: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(InboxMessage).options(selectinload(InboxMessage.patient), selectinload(InboxMessage.submission))
    if status:
        q = q.filter(InboxMessage.status == status)
    return [_out(m) for m in q.order_by(InboxMessage.received_at.desc()).limit(200).all()]


@router.post("/api/inbox/ingest")
async def ingest_message(payload: IngestIn, db: Session = Depends(get_db)):
    return _out(await ingest(db, payload.source, payload.body, payload.sender, payload.subject))


@router.post("/api/inbox/fhir")
async def ingest_fhir(resource: dict, db: Session = Depends(get_db)):
    """Accepts a FHIR R4 ServiceRequest (the format EHRs use for referrals)."""
    if resource.get("resourceType") != "ServiceRequest":
        raise HTTPException(status_code=400, detail="Expected a FHIR ServiceRequest resource")
    subject = resource.get("subject", {})
    code = resource.get("code", {}).get("text") or (resource.get("code", {}).get("coding") or [{}])[0].get("display", "")
    notes = " ".join(n.get("text", "") for n in resource.get("note", []))
    body = (f"FHIR ServiceRequest. Patient: {subject.get('display', '')} {subject.get('reference', '')}. "
            f"Service: {code}. Priority: {resource.get('priority', 'routine')}. {notes}")
    sender = resource.get("requester", {}).get("display", "EHR")
    return _out(await ingest(db, "ehr_fhir", body, sender, f"ServiceRequest: {code}"))


@router.post("/api/inbox/import-csv")
async def import_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Bulk intake. Columns: body (required), source, sender, subject."""
    text = (await file.read()).decode("utf-8", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "body" not in rows[0]:
        raise HTTPException(status_code=400, detail="CSV needs a 'body' column")
    if len(rows) > 200:
        raise HTTPException(status_code=400, detail="Limit is 200 rows per import")
    counts = {"Auto-created": 0, "Needs review": 0}
    for r in rows:
        src = (r.get("source") or "csv").strip()
        m = await ingest(db, src if src in SOURCES else "csv", r.get("body", ""), r.get("sender"), r.get("subject"))
        counts[m.status] = counts.get(m.status, 0) + 1
    return {"imported": len(rows), **counts}


@router.post("/api/inbox/{message_id}/approve")
async def approve(message_id: str, payload: ApproveIn, db: Session = Depends(get_db)):
    msg = db.query(InboxMessage).filter(InboxMessage.id == message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbox message not found")
    if msg.referral_id:
        raise HTTPException(status_code=409, detail="A referral was already created from this message")
    pid = payload.patient_id or msg.patient_id
    spec = payload.specialty or msg.specialty
    patient = db.query(Patient).filter(Patient.id == pid).first() if pid else None
    if not patient:
        raise HTTPException(status_code=400, detail="Choose a patient before approving")
    if spec not in ai.SPECIALTIES:
        raise HTTPException(status_code=400, detail="Choose a specialty before approving")
    urgency = payload.urgency or msg.urgency or "Routine"
    note = f"[{msg.source}] {(json.loads(msg.extracted or '{}').get('summary') or msg.body)[:200]}"
    if urgency != "Routine":
        note += f" (urgency: {urgency})"
    ref = await create_referral_record(db, patient, spec, note, origin=f"{msg.source} inbox (approved)")
    msg.patient_id, msg.specialty, msg.urgency = patient.id, spec, urgency
    msg.referral_id = ref.id
    msg.status = "Approved"
    msg.handled_at = datetime.utcnow()
    db.commit()
    db.refresh(msg)
    return _out(msg)


class NewPatientIn(BaseModel):
    insurance_plan_id: Optional[str] = None
    date_of_birth: Optional[str] = None


@router.get("/api/insurance-plans")
def insurance_plans(db: Session = Depends(get_db)):
    from models import InsurancePlan
    return [{"id": p.id, "name": p.name, "network_id": p.network_id} for p in db.query(InsurancePlan).all()]


@router.post("/api/inbox/{message_id}/create-patient")
def create_patient_from_message(message_id: str, payload: NewPatientIn, db: Session = Depends(get_db)):
    """Adds the person named in an outside request as a new patient, then links them to the request."""
    msg = db.query(InboxMessage).filter(InboxMessage.id == message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbox message not found")
    if msg.patient_id:
        raise HTTPException(status_code=409, detail="This request is already linked to a patient")
    sub = msg.submission
    if not sub or not sub.patient_first_name or not sub.patient_last_name:
        raise HTTPException(status_code=400, detail="This request has no patient name to add")
    dob = payload.date_of_birth or sub.patient_dob
    if not dob:
        raise HTTPException(status_code=400, detail="Add the patient's date of birth first")
    p = Patient(first_name=sub.patient_first_name.strip(), last_name=sub.patient_last_name.strip(),
                date_of_birth=dob, insurance_plan_id=payload.insurance_plan_id or None)
    db.add(p)
    db.flush()
    msg.patient_id = p.id
    extra = json.loads(msg.extracted or "{}")
    extra["missing"] = [m for m in extra.get("missing", []) if "patient" not in m]
    extra["patient_matched_by"] = "added as a new patient"
    msg.extracted = json.dumps(extra)
    db.commit()
    db.refresh(msg)
    return _out(msg)


@router.post("/api/inbox/{message_id}/dismiss")
def dismiss(message_id: str, db: Session = Depends(get_db)):
    msg = db.query(InboxMessage).filter(InboxMessage.id == message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbox message not found")
    if msg.referral_id:
        raise HTTPException(status_code=409, detail="A referral already exists for this message")
    msg.status = "Dismissed"
    msg.handled_at = datetime.utcnow()
    db.commit()
    return _out(msg)


# ------------------------------------------------------------------ demo data from many sources

SAMPLES = [
    ("fax", "Riverside Family Medicine", "Referral request",
     "Please schedule {pt} (DOB {dob}) with cardiology for evaluation of intermittent palpitations. Routine."),
    ("email", "front.desk@lakeview-clinic.example", "Patient needs a skin check",
     "Hi, could you get {pt} in to see a dermatologist? Changing mole on the left arm, would like it seen soon."),
    ("portal", "Patient portal", "Message from patient",
     "This is {pt}. I have had knee pain since a fall last week. Can I see an orthopedic doctor?"),
    ("phone", "Voicemail transcript", "Callback request",
     "Voicemail from {pt}: my doctor said I need to see an endocrinologist about my A1C, please call me back."),
    ("ehr_fhir", "Dr. A. Morgan (EHR)", "ServiceRequest: Cardiology consult",
     "FHIR ServiceRequest. Patient: {pt} {ehr}. Service: Cardiology consult. Priority: urgent. Elevated blood pressure readings over three visits."),
    ("fax", "Unknown sender", "Referral",
     "Please refer my patient to a specialist for ongoing issues. Thank you."),
    ("phone", "Voicemail transcript", "Urgent",
     "Voicemail from {pt}: crushing chest pain and shortness of breath, needs cardiology STAT."),
    ("email", "referrals@northside.example", "New referral",
     "Referral request for Jonathan Reyes, cardiology, routine follow-up."),
    ("portal", "Patient portal", "Message from patient",
     "{pt} here, my thyroid levels were high at the last visit and I would like an endocrinology appointment."),
]


@router.post("/api/inbox/simulate")
async def simulate_intake(count: int = 6, db: Session = Depends(get_db)):
    """Drops realistic messages from several channels into the pipeline, including awkward ones
    (no patient, unknown patient, possible emergency) so the review path is visible in a demo."""
    patients = db.query(Patient).all()
    if not patients:
        raise HTTPException(status_code=400, detail="Seed patients first")
    count = max(1, min(count, 20))
    picks = random.sample(SAMPLES, k=min(count, len(SAMPLES)))
    created = []
    for source, sender, subject, tmpl in picks:
        p = random.choice(patients)
        body = tmpl.format(pt=f"{p.first_name} {p.last_name}", dob=p.date_of_birth, ehr=p.ehr_patient_id or "")
        m = await ingest(db, source, body, sender, subject)
        created.append(m.status)
    return {"ingested": len(created), "auto_created": created.count("Auto-created"),
            "needs_review": created.count("Needs review")}


# ------------------------------------------------------------------ chat, AI status, explanation

@router.get("/api/ai/status")
def ai_status():
    return {"provider": ai.provider(), "model": ai.AI_MODEL if ai.provider() != "rules" else None,
            "auto_create": ai.AUTO_CREATE_ENABLED, "auto_create_threshold": ai.AUTO_CREATE_THRESHOLD,
            "sources": SOURCES}


@router.get("/api/referrals/{referral_id}/match-explanation")
def match_explanation(referral_id: str, db: Session = Depends(get_db)):
    r = db.query(Referral).filter(Referral.id == referral_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Referral not found")
    return explain_providers(db, r.patient, r.specialty_requested)
