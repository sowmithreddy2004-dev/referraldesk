"""Ways for people OUTSIDE the office to send referrals in.

  1. Public referral form    POST /api/public/referrals        (clinics and patients, no account)
  2. Status tracking         GET  /api/public/track/{code}     (sender checks progress with their code)
  3. Partner API             POST /api/partner/referrals       (X-API-Key; JSON or FHIR ServiceRequest)
  4. Email / fax / SMS in    POST /api/inbound/{channel}/{token}
                             (webhook target for SendGrid/Mailgun inbound parse, fax-to-text and
                              SMS gateways such as Twilio; the token says which partner it is)
  5. Partner management      /api/partners                     (create, rotate key, disable)

Everything lands in the same inbox and goes through the same triage. Rules:
  * Anonymous channels (public form) never auto-create; a coordinator always reviews.
  * Partners marked trusted may auto-create when triage is confident, like internal channels.
  * API keys are stored only as SHA-256 hashes and shown once.
  * The tracking endpoint reveals only a coarse status, never patient details.
  * Partner management and the summary need a signed-in coordinator (see auth.py).
"""
import hashlib
import hmac
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import ai
from database import get_db
from inbox_routes import ingest, _out
from models import ExternalSubmission, InboxMessage, Patient, Referral, ReferralPartner

router = APIRouter()

ORG_NAME = os.getenv("ORG_NAME", "ReferralDesk Specialty Network")
PUBLIC_RATE_LIMIT = int(os.getenv("PUBLIC_RATE_LIMIT", "10"))       # submissions per IP per hour
# Public requests become referrals on their own only when the patient is already on file and the
# name AND date of birth match exactly (plus the usual triage rules). Set to false to review all.
PUBLIC_AUTO_CREATE = os.getenv("PUBLIC_AUTO_CREATE", "true").lower() == "true"
INBOUND_CHANNELS = {"email": "email", "fax": "fax", "sms": "sms"}

# ------------------------------------------------------------------ helpers

_hits: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def _rate_limit(key: str, limit: int, window: int = 3600):
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(status_code=429, detail="Too many submissions from this address. Please try again later or call the office.")
    q.append(now)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _clean(v: Optional[str], n: int = 200) -> Optional[str]:
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v[:n] or None


def _record(db: Session, msg: InboxMessage, channel: str, partner: ReferralPartner | None = None,
            **who) -> ExternalSubmission:
    sub = ExternalSubmission(inbox_message_id=msg.id, channel=channel,
                             partner_id=partner.id if partner else None,
                             **{k: _clean(v) for k, v in who.items()})
    db.add(sub)
    if partner:
        partner.submissions = (partner.submissions or 0) + 1
        partner.last_used_at = datetime.utcnow()
    db.commit()
    db.refresh(sub)
    return sub



def _partner_by_key(db: Session, key: Optional[str]) -> ReferralPartner:
    if not key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header")
    p = db.query(ReferralPartner).filter(ReferralPartner.api_key_hash == _hash(key)).first()
    if not p or not p.active:
        raise HTTPException(status_code=401, detail="Invalid or disabled API key")
    return p


def _partner_by_token(db: Session, token: str) -> ReferralPartner:
    p = db.query(ReferralPartner).filter(ReferralPartner.inbound_token == token).first()
    if not p or not p.active or not hmac.compare_digest(p.inbound_token, token):
        raise HTTPException(status_code=404, detail="Unknown inbound address")
    return p


# ------------------------------------------------------------------ 1. public form

class PublicReferralIn(BaseModel):
    submitter_type: str = Field("clinic", pattern="^(clinic|patient)$")
    submitter_name: str = Field(..., min_length=2, max_length=120)
    submitter_org: Optional[str] = Field(None, max_length=160)
    submitter_email: Optional[str] = Field(None, max_length=160)
    submitter_phone: Optional[str] = Field(None, max_length=40)
    patient_first_name: str = Field(..., min_length=1, max_length=80)
    patient_last_name: str = Field(..., min_length=1, max_length=80)
    patient_dob: Optional[str] = Field(None, max_length=20)
    specialty: Optional[str] = None
    urgency: str = Field("Routine", pattern="^(Routine|Urgent)$")
    reason: str = Field(..., min_length=5, max_length=4000)
    consent: bool
    website: Optional[str] = None          # honeypot: real people never fill this hidden field
    source_site: Optional[str] = Field(None, max_length=120)  # set by the website widget


@router.get("/api/public/intake-config")
def intake_config():
    return {"org_name": ORG_NAME, "specialties": ai.SPECIALTIES, "urgencies": ["Routine", "Urgent"],
            "emergency_notice": "This form is not for emergencies. If this is a medical emergency, call 911."}


@router.post("/api/public/referrals")
async def public_referral(payload: PublicReferralIn, request: Request, db: Session = Depends(get_db)):
    if payload.website:  # bot filled the honeypot: pretend success, store nothing
        return {"tracking_id": secrets.token_hex(16), "status": "Received"}
    if not payload.consent:
        raise HTTPException(status_code=400, detail="Please confirm you have the patient's consent to share this information")
    if not (payload.submitter_email or payload.submitter_phone):
        raise HTTPException(status_code=400, detail="Give an email or phone number so the office can reach you")
    if payload.specialty and payload.specialty not in ai.SPECIALTIES:
        raise HTTPException(status_code=400, detail=f"Specialty must be one of {ai.SPECIALTIES}")
    _rate_limit(f"public:{_client_ip(request)}", PUBLIC_RATE_LIMIT)

    who = "Patient self-referral" if payload.submitter_type == "patient" else "Clinic referral"
    body = (f"{who} via online form. Patient: {payload.patient_first_name} {payload.patient_last_name}"
            f"{' (DOB ' + payload.patient_dob + ')' if payload.patient_dob else ''}. "
            f"{'Specialty requested: ' + payload.specialty + '. ' if payload.specialty else ''}"
            f"Urgency: {payload.urgency}. Reason: {payload.reason}")
    sender = payload.submitter_org or payload.submitter_name
    site = re.sub(r"[^a-z0-9.\-]", "", (payload.source_site or "").lower())[:80]
    if site:
        body += f" Sent from the referral form on {site}."
        sender = f"{sender} (via {site})"

    def verified(result):
        if not PUBLIC_AUTO_CREATE:
            return False, "Public form requests are set to always be reviewed"
        p = db.query(Patient).filter(Patient.id == result["patient_id"]).first() if result["patient_id"] else None
        same = (p and payload.patient_dob and p.date_of_birth == payload.patient_dob.strip()
                and p.first_name.lower() == payload.patient_first_name.strip().lower()
                and p.last_name.lower() == payload.patient_last_name.strip().lower())
        if same:
            return True, None
        return False, "Sent through the public form and the patient's name and date of birth don't both match a record: check before creating"

    msg = await ingest(db, "web_form", body, sender, f"{who}: {payload.specialty or 'specialty not given'}",
                       allow_auto=verified)
    sub = _record(db, msg, "web_form", submitter_type=payload.submitter_type,
                  submitter_name=payload.submitter_name, submitter_org=payload.submitter_org,
                  submitter_email=payload.submitter_email, submitter_phone=payload.submitter_phone,
                  patient_first_name=payload.patient_first_name, patient_last_name=payload.patient_last_name,
                  patient_dob=payload.patient_dob)
    accepted = msg.status == "Auto-created"
    return {"tracking_id": sub.id, "status": "Accepted" if accepted else "Received",
            "message": ("Thanks. The referral has been accepted and the team is finding a specialist."
                        if accepted else "Thanks. The referral team will review this, usually within one business day.")}


# ------------------------------------------------------------------ 2. tracking

def _public_status(msg: InboxMessage, referral: Referral | None) -> tuple[str, str, int]:
    """(label, explanation, step 0-3) safe to show to the sender."""
    if msg.status == "Dismissed":
        return "Closed", "The referral team closed this request. They will contact you if anything else is needed.", 3
    if not referral:
        return "In review", "A referral coordinator is reviewing the request.", 1
    st = referral.status.value
    if st in ("New", "Matching", "Overdue"):
        return "Accepted", "Accepted. The team is finding an in-network specialist.", 2
    if st == "Scheduled":
        return "Scheduled", "A specialist has been assigned. The office will contact the patient with the appointment.", 3
    return "Completed", "This referral is complete.", 3


@router.get("/api/public/track/{tracking_id}")
def track(tracking_id: str, request: Request, db: Session = Depends(get_db)):
    _rate_limit(f"track:{_client_ip(request)}", 120)
    sub = db.query(ExternalSubmission).filter(ExternalSubmission.id == tracking_id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="No referral found for that tracking code")
    msg = sub.inbox_message
    ref = db.query(Referral).filter(Referral.id == msg.referral_id).first() if msg.referral_id else None
    label, text, step = _public_status(msg, ref)
    return {"tracking_id": sub.id, "status": label, "detail": text, "step": step,
            "submitted_at": sub.created_at.isoformat() + "Z", "org_name": ORG_NAME,
            "steps": ["Received", "In review", "Accepted", "Scheduled"]}


# ------------------------------------------------------------------ 3. partner API

class PartnerReferralIn(BaseModel):
    patient_first_name: Optional[str] = None
    patient_last_name: Optional[str] = None
    patient_dob: Optional[str] = None
    ehr_patient_id: Optional[str] = None
    specialty: Optional[str] = None
    urgency: Optional[str] = "Routine"
    reason: Optional[str] = None
    referring_provider: Optional[str] = None
    external_id: Optional[str] = None   # the partner's own reference, echoed back


@router.post("/api/partner/referrals")
async def partner_referral(payload: dict, request: Request, x_api_key: Optional[str] = Header(default=None),
                           db: Session = Depends(get_db)):
    """Accepts either our JSON shape or a FHIR R4 ServiceRequest."""
    partner = _partner_by_key(db, x_api_key)
    _rate_limit(f"partner:{partner.id}", 600)
    if payload.get("resourceType") == "ServiceRequest":
        subj = payload.get("subject", {})
        code = payload.get("code", {}).get("text") or (payload.get("code", {}).get("coding") or [{}])[0].get("display", "")
        notes = " ".join(n.get("text", "") for n in payload.get("note", []))
        body = (f"FHIR ServiceRequest from {partner.name}. Patient: {subj.get('display', '')} {subj.get('reference', '')}. "
                f"Service: {code}. Priority: {payload.get('priority', 'routine')}. {notes}")
        source, subject, ext = "ehr_fhir", f"ServiceRequest: {code}", payload.get("id")
        referrer = (payload.get("requester") or {}).get("display")
    else:
        try:
            p = PartnerReferralIn(**payload)
        except Exception as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not (p.reason or p.specialty):
            raise HTTPException(status_code=422, detail="Give at least a specialty or a reason")
        name = " ".join(x for x in (p.patient_first_name, p.patient_last_name) if x)
        body = (f"Referral from {partner.name}. Patient: {name} {p.ehr_patient_id or ''}"
                f"{' (DOB ' + p.patient_dob + ')' if p.patient_dob else ''}. "
                f"{'Specialty: ' + p.specialty + '. ' if p.specialty else ''}Urgency: {p.urgency or 'Routine'}. "
                f"{p.reason or ''}")
        source, subject, ext, referrer = "partner_api", f"{p.specialty or 'Referral'} from {partner.name}", p.external_id, p.referring_provider
    msg = await ingest(db, source, body, partner.name, subject, allow_auto=bool(partner.trusted),
                       review_reason="Partner is not marked trusted: review before creating")
    sub = _record(db, msg, source, partner, submitter_type="partner", submitter_name=referrer,
                  submitter_org=partner.name, submitter_email=partner.contact_email)
    return {"tracking_id": sub.id, "external_id": ext, "inbox_status": msg.status,
            "referral_id": msg.referral_id, "triage": {"specialty": msg.specialty, "urgency": msg.urgency,
                                                       "confidence": msg.confidence}}


# ------------------------------------------------------------------ 4. email / fax / sms webhooks

@router.post("/api/inbound/{channel}/{token}")
async def inbound(channel: str, token: str, request: Request, db: Session = Depends(get_db)):
    """Point an inbound-mail parser, fax-to-text service or SMS gateway here.
    Understands SendGrid/Mailgun inbound parse fields, Twilio SMS fields and plain JSON
    ({"from", "subject", "text"})."""
    if channel not in INBOUND_CHANNELS:
        raise HTTPException(status_code=404, detail="Channel must be email, fax or sms")
    partner = _partner_by_token(db, token)
    _rate_limit(f"inbound:{partner.id}", 600)
    ctype = request.headers.get("content-type", "")
    if "json" in ctype:
        data = await request.json()
    else:
        data = dict(await request.form())
    sender = data.get("from") or data.get("sender") or data.get("From") or partner.name
    subject = data.get("subject") or data.get("Subject")
    text = (data.get("stripped-text") or data.get("text") or data.get("body-plain") or data.get("Body")
            or data.get("body") or "")
    if not str(text).strip():
        raise HTTPException(status_code=400, detail="No message text found (expected text, body-plain or Body)")
    msg = await ingest(db, INBOUND_CHANNELS[channel], str(text), _clean(str(sender)), _clean(subject),
                       allow_auto=bool(partner.trusted),
                       review_reason="Partner is not marked trusted: review before creating")
    sub = _record(db, msg, channel, partner, submitter_type="partner", submitter_org=partner.name,
                  submitter_email=str(sender) if "@" in str(sender) else None,
                  submitter_phone=str(sender) if channel == "sms" else None)
    return {"ok": True, "tracking_id": sub.id, "inbox_status": msg.status}


# ------------------------------------------------------------------ 5. partner management

class PartnerIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    contact_email: Optional[str] = Field(None, max_length=160)
    trusted: bool = True


def _partner_out(p: ReferralPartner, key: str | None = None) -> dict:
    out = {"id": p.id, "name": p.name, "contact_email": p.contact_email, "trusted": bool(p.trusted),
           "active": bool(p.active), "key_prefix": p.key_prefix, "inbound_token": p.inbound_token,
           "submissions": p.submissions or 0,
           "created_at": p.created_at.isoformat() + "Z" if p.created_at else None,
           "last_used_at": p.last_used_at.isoformat() + "Z" if p.last_used_at else None}
    if key:
        out["api_key"] = key  # shown once
    return out


def _new_key() -> str:
    return "rdk_" + secrets.token_urlsafe(24)


@router.get("/api/partners")
def list_partners(db: Session = Depends(get_db)):
    return [_partner_out(p) for p in db.query(ReferralPartner).order_by(ReferralPartner.created_at.desc()).all()]


@router.post("/api/partners")
def create_partner(payload: PartnerIn, db: Session = Depends(get_db)):
    key = _new_key()
    p = ReferralPartner(name=payload.name.strip(), contact_email=payload.contact_email, trusted=payload.trusted,
                        api_key_hash=_hash(key), key_prefix=key[:10], inbound_token=secrets.token_urlsafe(18),
                        active=True, submissions=0)
    db.add(p)
    db.commit()
    db.refresh(p)
    return _partner_out(p, key)


@router.post("/api/partners/{partner_id}/rotate-key")
def rotate_key(partner_id: str, db: Session = Depends(get_db)):
    p = db.query(ReferralPartner).filter(ReferralPartner.id == partner_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    key = _new_key()
    p.api_key_hash, p.key_prefix = _hash(key), key[:10]
    p.inbound_token = secrets.token_urlsafe(18)
    db.commit()
    return _partner_out(p, key)


class PartnerPatch(BaseModel):
    active: Optional[bool] = None
    trusted: Optional[bool] = None


@router.patch("/api/partners/{partner_id}")
def update_partner(partner_id: str, payload: PartnerPatch, db: Session = Depends(get_db)):
    p = db.query(ReferralPartner).filter(ReferralPartner.id == partner_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    if payload.active is not None:
        p.active = payload.active
    if payload.trusted is not None:
        p.trusted = payload.trusted
    db.commit()
    return _partner_out(p)


@router.get("/api/intake/summary")
def intake_summary(db: Session = Depends(get_db)):
    """Counts by channel for the Channels screen."""
    rows = db.query(ExternalSubmission.channel).all()
    counts: dict[str, int] = {}
    for (c,) in rows:
        counts[c] = counts.get(c, 0) + 1
    return {"by_channel": counts, "partners": db.query(ReferralPartner).count(), "org_name": ORG_NAME}
