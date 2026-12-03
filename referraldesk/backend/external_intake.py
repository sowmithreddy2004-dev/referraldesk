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
import io
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import ai
from database import get_db
from inbox_routes import ingest, _out, copy_attachments_to_referral
from settings import get_settings, public_branding
from gcs_storage import safe_name, save_upload
from models import ExternalSubmission, InboxAttachment, InboxMessage, Patient, Referral, ReferralPartner

router = APIRouter()

PUBLIC_RATE_LIMIT = int(os.getenv("PUBLIC_RATE_LIMIT", "10"))       # submissions per IP per hour
# Whether verified public requests may become referrals on their own is a per-client setting
# (settings.public_auto_create); see the verified() check in public_referral.
MAX_FILES = 5
MAX_FILE_MB = 10
ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".doc", ".docx", ".txt", ".rtf", ".tif", ".tiff",
               ".mp3", ".wav", ".m4a", ".ogg", ".webm", ".amr"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".webm", ".amr"}
TRANSCRIBE_URL = os.getenv("TRANSCRIBE_URL", "")  # the Whisper service, e.g. http://transcriber:9100
UPLOAD_WINDOW_HOURS = 2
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
    return {**public_branding(), "specialties": ai.SPECIALTIES, "urgencies": ["Routine", "Urgent"],
            "max_files": MAX_FILES, "max_file_mb": MAX_FILE_MB, "file_types": sorted(ALLOWED_EXT)}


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
        if not get_settings(db)["public_auto_create"]:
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
                        if accepted else f"Thanks. The referral team will review this, usually within {get_settings(db)['review_time']}.")}


@router.post("/api/public/referrals/{tracking_id}/attachments")
async def public_attachment(tracking_id: str, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Adds one file to a request just sent. The tracking code (a random UUID only the sender has)
    authorises it, for a short time after sending, up to MAX_FILES files."""
    _rate_limit(f"upload:{_client_ip(request)}", 40)
    sub = db.query(ExternalSubmission).filter(ExternalSubmission.id == tracking_id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="No referral found for that tracking code")
    if (datetime.utcnow() - sub.created_at).total_seconds() > UPLOAD_WINDOW_HOURS * 3600:
        raise HTTPException(status_code=403, detail="Files can only be added just after sending. Please send a new referral.")
    return await save_attachment(db, sub.inbox_message, file)


async def transcribe(data: bytes, name: str) -> str | None:
    """Speech to text with the open-source Whisper model (our transcriber service). None if unavailable."""
    if not TRANSCRIBE_URL:
        return None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=180.0) as c:
            r = await c.post(f"{TRANSCRIBE_URL}/transcribe", files={"file": (name, data)})
        if r.status_code == 200:
            text = " ".join((r.json().get("text") or "").split())
            return text[:6000] or None
    except Exception:
        pass
    return None


async def read_contents(data: bytes, ext: str, name: str) -> tuple[str | None, str | None]:
    """(text, how) for any attachment: PDF text layer, Claude vision for scans and photos, Whisper for audio."""
    if ext == ".pdf":
        text = _pdf_text(data)
        if text and len(text) > 40:
            return text, "pdf"
        text = await ai.read_file(data, ext)
        return (text, "claude") if text else (None, None)
    if ext in ai.IMAGE_TYPES:
        text = await ai.read_file(data, ext)
        return (text, "claude") if text else (None, None)
    if ext in AUDIO_EXT:
        text = await transcribe(data, name)
        return (text, "whisper") if text else (None, None)
    if ext == ".txt":
        return data[:6000].decode("utf-8", errors="replace"), "text"
    return None, None


async def save_attachment(db: Session, msg: InboxMessage, file: UploadFile, known_text: str | None = None) -> dict:
    name = safe_name(file.filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status_code=400, detail=f"{name}: this type of file can't be attached. Use PDF, an image, Word or text.")
    if db.query(InboxAttachment).filter(InboxAttachment.inbox_message_id == msg.id).count() >= MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Up to {MAX_FILES} files can be attached")
    data = await file.read(MAX_FILE_MB * 1024 * 1024 + 1)
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"{name} is larger than {MAX_FILE_MB} MB")
    if not data:
        raise HTTPException(status_code=400, detail=f"{name} is empty")
    path = save_upload(f"inbox/{msg.id}/{secrets.token_hex(4)}-{name}", io.BytesIO(data), file.content_type)
    text, how = (known_text, "whisper") if known_text else await read_contents(data, ext, name)
    att = InboxAttachment(inbox_message_id=msg.id, file_name=name, content_type=file.content_type,
                          size_bytes=len(data), storage_path=path, text_excerpt=text)
    db.add(att)
    db.commit()
    if msg.referral_id:
        copy_attachments_to_referral(db, msg)
    elif msg.status == "Needs review" and att.text_excerpt and (not msg.patient_id or not msg.specialty):
        await _retriage_with_attachments(db, msg)
    return {"id": att.id, "file_name": att.file_name, "size_bytes": att.size_bytes, "read_by": how}


def _pdf_text(data: bytes) -> str | None:
    """Text from a PDF (first pages only), so triage can read an attached referral letter."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = " ".join((p.extract_text() or "") for p in reader.pages[:4])
        text = " ".join(text.split())
        return text[:6000] or None
    except Exception:
        return None


async def _retriage_with_attachments(db: Session, msg: InboxMessage):
    """Fill in what the message lacked (patient, specialty) from attached letters. Never auto-creates."""
    letters = " ".join(a.text_excerpt for a in msg.attachments if a.text_excerpt)
    result = await ai.triage(db, f"{msg.subject or ''}\n{msg.body}\n{letters}")
    extra = json.loads(msg.extracted or "{}")
    changed = []
    if not msg.patient_id and result["patient_id"]:
        msg.patient_id = result["patient_id"]
        extra["patient_matched_by"] = f"{result['patient_matched_by']} in an attached file"
        changed.append("patient")
    if not msg.specialty and result["specialty"]:
        msg.specialty = result["specialty"]
        changed.append("specialty")
    if changed:
        order = ["Routine", "Urgent", "Emergent"]
        msg.urgency = max(msg.urgency or "Routine", result["urgency"], key=order.index)
        extra["missing"] = result["missing"]
        extra["flags"] = list(dict.fromkeys(extra.get("flags", []) + result["flags"]))
        extra["flags"].append(f"{' and '.join(changed).capitalize()} read from an attached file: check before creating")
        msg.extracted = json.dumps(extra)
        msg.confidence = max(msg.confidence or 0, result["confidence"])
        db.commit()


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
            "submitted_at": sub.created_at.isoformat() + "Z", "org_name": get_settings(db)["org_name"],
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
    if channel == "voicemail":  # same address pattern, handled by the voicemail route below
        return await inbound_voicemail(token, request, db)
    if channel not in INBOUND_CHANNELS:
        raise HTTPException(status_code=404, detail="Channel must be email, fax, sms or voicemail")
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
    has_files = "json" not in ctype and any(hasattr(v, "filename") and hasattr(v, "read") for v in data.values())
    if not str(text).strip():
        if not has_files:
            raise HTTPException(status_code=400, detail="No message text found (expected text, body-plain or Body)")
        text = f"{channel.capitalize()} received with no covering text; see the attached file(s)."
    msg = await ingest(db, INBOUND_CHANNELS[channel], str(text), _clean(str(sender)), _clean(subject),
                       allow_auto=bool(partner.trusted),
                       review_reason="Partner is not marked trusted: review before creating")
    sub = _record(db, msg, channel, partner, submitter_type="partner", submitter_org=partner.name,
                  submitter_email=str(sender) if "@" in str(sender) else None,
                  submitter_phone=str(sender) if channel == "sms" else None)
    saved, skipped = 0, []
    if "json" not in ctype:
        for value in data.values():
            if hasattr(value, "filename") and hasattr(value, "read") and saved < MAX_FILES:
                try:
                    await save_attachment(db, msg, value)
                    saved += 1
                except HTTPException as e:
                    skipped.append(e.detail)
    return {"ok": True, "tracking_id": sub.id, "inbox_status": msg.status, "attachments": saved, "skipped": skipped}


async def voicemail_to_inbox(db: Session, audio: bytes, filename: str, caller: str, allow_auto,
                             partner: ReferralPartner | None = None) -> InboxMessage:
    transcript = await transcribe(audio, filename)
    body = (f"Voicemail from {caller}: {transcript}" if transcript
            else f"Voicemail from {caller}. It couldn't be transcribed automatically; listen to the attached recording.")
    msg = await ingest(db, "phone", body, f"Voicemail: {caller}", "Voicemail", allow_auto=allow_auto,
                       review_reason="Voicemail from a partner who isn't trusted: review before creating")
    if partner:
        _record(db, msg, "voicemail", partner, submitter_type="partner", submitter_org=partner.name,
                submitter_phone=caller if caller and caller[0] in "+0123456789" else None)
    up = UploadFile(file=io.BytesIO(audio), filename=filename)
    await save_attachment(db, msg, up, known_text=transcript)
    db.refresh(msg)
    return msg


@router.post("/api/inbound/voicemail/{token}")
async def inbound_voicemail(token: str, request: Request, db: Session = Depends(get_db)):
    """Point a phone system's voicemail/recording webhook here (Twilio: RecordingUrl + From), or post the
    audio file as 'audio'. The recording is transcribed with Whisper and lands in the inbox."""
    partner = _partner_by_token(db, token)
    _rate_limit(f"inbound:{partner.id}", 600)
    form = dict(await request.form())
    caller = str(form.get("From") or form.get("from") or form.get("caller") or "unknown caller")[:60]
    audio, filename = None, "voicemail.mp3"
    if hasattr(form.get("audio"), "read"):
        audio = await form["audio"].read(MAX_FILE_MB * 1024 * 1024 + 1)
        filename = safe_name(form["audio"].filename or filename)
    elif form.get("RecordingUrl"):
        url = str(form["RecordingUrl"])
        if not url.startswith("https://api.twilio.com/"):  # only fetch from Twilio, never arbitrary addresses
            raise HTTPException(status_code=400, detail="RecordingUrl must be a Twilio recording")
        import httpx
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as c:
            r = await c.get(url + ("" if url.endswith((".mp3", ".wav")) else ".mp3"))
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="Couldn't download the recording")
        audio = r.content
    if not audio or len(audio) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"Send the recording as 'audio' (up to {MAX_FILE_MB} MB) or a Twilio RecordingUrl")
    msg = await voicemail_to_inbox(db, audio, filename, caller, bool(partner.trusted), partner)
    return {"ok": True, "inbox_status": msg.status, "transcribed": not msg.body.endswith("attached recording.")}


@router.post("/api/inbox/voicemail")
async def upload_voicemail(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """A coordinator adds a voicemail recording by hand; it's transcribed and triaged like any request."""
    ext = os.path.splitext(safe_name(file.filename))[1].lower()
    if ext not in AUDIO_EXT:
        raise HTTPException(status_code=400, detail="Choose an audio file (mp3, wav, m4a, ogg, webm or amr)")
    audio = await file.read(MAX_FILE_MB * 1024 * 1024 + 1)
    if len(audio) > MAX_FILE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"Recordings up to {MAX_FILE_MB} MB")
    msg = await voicemail_to_inbox(db, audio, safe_name(file.filename), "uploaded recording", True)
    return _out(msg)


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
    return {"by_channel": counts, "partners": db.query(ReferralPartner).count(), "org_name": get_settings(db)["org_name"]}
