"""Insights and outbound messages.

  * Referrals at risk of stalling: why each one is likely to get stuck, so nothing sits unnoticed.
  * Daily summary: volumes, outcomes, delays and the busiest senders, with a short written
    summary from Claude when it is connected.
  * Drafted messages: a chaser to the sender when information is missing, and status updates to
    the referrer or the patient. Written by Claude when connected, otherwise from templates.
  * Email (optional): if SMTP_HOST is set, drafts can be sent from the app and the daily summary is
    emailed to admins each morning. Without it, drafts open in the user's own email app.
"""
import asyncio
import json
import os
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import ai
from database import SessionLocal, get_db
from matching import explain_providers
from models import (AppSetting, ExternalSubmission, InboxMessage, Patient, PatientPreference, ProviderCapacity,
                    Referral, ReferralEvent, ReferralStatus, User)
from settings import get_settings

router = APIRouter()

OPEN = (ReferralStatus.NEW, ReferralStatus.MATCHING, ReferralStatus.SCHEDULED, ReferralStatus.OVERDUE)


# ================================================================== stall risk

def referral_risks(db: Session, r: Referral, caps: dict | None = None, now: datetime | None = None) -> list[dict]:
    """Reasons this referral is likely to stall, most serious first. Empty when it looks fine."""
    now = now or datetime.utcnow()
    out = []
    if r.status == ReferralStatus.COMPLETED:
        return out
    if r.status == ReferralStatus.OVERDUE:
        out.append({"level": "high", "text": "Past its due time"})
    if r.status in (ReferralStatus.NEW, ReferralStatus.MATCHING) and not r.matched_provider_id:
        ex = explain_providers(db, r.patient, r.specialty_requested)
        if not any(c["eligible"] for c in ex["candidates"]):
            out.append({"level": "high", "text": "No provider can take this patient: it won't match on its own (check networks, capacity and travel limit)"})
        hours = (now - r.created_at).total_seconds() / 3600
        if hours > 24:
            out.append({"level": "medium", "text": f"Waiting for a provider for {round(hours / 24, 1)} days"})
    if r.sla_due_at and r.status not in (ReferralStatus.COMPLETED, ReferralStatus.OVERDUE):
        h = (r.sla_due_at - now).total_seconds() / 3600
        if 0 <= h < 24 and r.status != ReferralStatus.SCHEDULED:
            out.append({"level": "medium", "text": f"Due in {round(h)} hours"})
    if r.matched_provider_id and r.status == ReferralStatus.SCHEDULED:
        cap = (caps or {}).get(r.matched_provider_id) or db.query(ProviderCapacity).filter(
            ProviderCapacity.provider_id == r.matched_provider_id).first()
        if cap and cap.wait_days and cap.wait_days > 30:
            out.append({"level": "medium", "text": f"Assigned provider's wait is {cap.wait_days} days"})
        if cap and not cap.accepts_new:
            out.append({"level": "high", "text": "Assigned provider has stopped taking new patients"})
    order = {"high": 0, "medium": 1}
    out.sort(key=lambda x: order[x["level"]])
    return out


def at_risk(db: Session) -> list[dict]:
    caps = {c.provider_id: c for c in db.query(ProviderCapacity).all()}
    rows = []
    for r in db.query(Referral).filter(Referral.status.in_(OPEN)).all():
        risks = referral_risks(db, r, caps)
        if risks:
            rows.append({"referral_id": r.id, "patient": f"{r.patient.first_name} {r.patient.last_name}",
                         "specialty": r.specialty_requested, "status": r.status.value,
                         "level": risks[0]["level"], "reasons": [x["text"] for x in risks]})
    rows.sort(key=lambda x: (x["level"] != "high", x["patient"]))
    return rows


@router.get("/api/insights/at-risk")
def at_risk_endpoint(db: Session = Depends(get_db)):
    return {"referrals": at_risk(db)}


# ================================================================== daily summary

def build_summary(db: Session, days: int = 1) -> dict:
    now = datetime.utcnow()
    since = now - timedelta(days=days)
    msgs = db.query(InboxMessage).filter(InboxMessage.received_at >= since).all()
    by_source, by_outcome, senders = {}, {}, {}
    for m in msgs:
        by_source[m.source] = by_source.get(m.source, 0) + 1
        by_outcome[m.status] = by_outcome.get(m.status, 0) + 1
        who = (m.submission.submitter_org if m.submission and m.submission.submitter_org else None) or m.sender or m.source
        senders[who] = senders.get(who, 0) + 1
    created = db.query(Referral).filter(Referral.created_at >= since).all()
    events = db.query(ReferralEvent).filter(ReferralEvent.created_at >= since).all()
    matched = [e for e in events if e.event_type in ("MATCHED", "PROVIDER_ASSIGNED")]
    completed = [e for e in events if e.event_type == "STATUS_CHANGED" and "to Completed" in (e.detail or "")]
    # time from creation to a provider, for referrals matched in the period
    waits = []
    for e in matched:
        r = db.query(Referral).filter(Referral.id == e.referral_id).first()
        if r:
            waits.append((e.created_at - r.created_at).total_seconds() / 3600)
    open_now = db.query(Referral).filter(Referral.status.in_(OPEN)).all()
    risky = at_risk(db)
    return {
        "period_days": days, "from": since.isoformat() + "Z", "to": now.isoformat() + "Z",
        "requests": {"total": len(msgs), "by_source": by_source, "by_outcome": by_outcome,
                     "auto_created": by_outcome.get("Auto-created", 0),
                     "waiting_for_review": db.query(InboxMessage).filter(InboxMessage.status == "Needs review").count()},
        "referrals": {"created": len(created), "matched": len(matched), "completed": len(completed),
                      "open": len(open_now), "overdue": sum(1 for r in open_now if r.status == ReferralStatus.OVERDUE),
                      "avg_hours_to_provider": round(sum(waits) / len(waits), 1) if waits else None},
        "by_specialty": _count([r.specialty_requested for r in created]),
        "top_senders": sorted(({"sender": k, "requests": v} for k, v in senders.items()), key=lambda x: -x["requests"])[:5],
        "at_risk": risky[:10], "at_risk_total": len(risky),
    }


def _count(items):
    out = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def template_summary(s: dict) -> str:
    rq, rf = s["requests"], s["referrals"]
    period = "today" if s["period_days"] == 1 else f"in the last {s['period_days']} days"
    src = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(rq["by_source"].items(), key=lambda kv: -kv[1])) or "none"
    lines = [f"{rq['total']} requests arrived {period} ({src}); {rq['auto_created']} became referrals on their own and "
             f"{rq['waiting_for_review']} are waiting for review.",
             f"{rf['created']} referrals were created, {rf['matched']} got a provider"
             + (f" (on average {rf['avg_hours_to_provider']} hours after creation)" if rf["avg_hours_to_provider"] is not None else "")
             + f", and {rf['completed']} were completed. {rf['open']} are open, {rf['overdue']} overdue."]
    if s["top_senders"]:
        lines.append("Busiest senders: " + ", ".join(f"{x['sender']} ({x['requests']})" for x in s["top_senders"][:3]) + ".")
    if s["at_risk_total"]:
        lines.append(f"{s['at_risk_total']} referral(s) are at risk of stalling; start with "
                     + ", ".join(f"{x['patient']} ({x['specialty']})" for x in s["at_risk"][:3]) + ".")
    return " ".join(lines)


async def written_summary(s: dict) -> tuple[str, str]:
    """A short summary for a manager. Claude when connected; otherwise a template."""
    if ai.provider() != "rules":
        try:
            r = await ai.llm_call(
                "You write a short daily operations summary for the manager of a medical referral office. Use only the "
                "figures given. 3-5 plain sentences: what came in, what got done, what is stuck and what to do first. "
                "No headings, no bullet points, no medical advice.",
                [{"role": "user", "content": json.dumps(s, default=str)}], max_tokens=400)
            text = ai._text_of(r).strip()
            if text:
                return text, "claude"
        except ai.AIUnavailable:
            pass
    return template_summary(s), "template"


@router.get("/api/reports/summary")
async def summary_endpoint(days: int = 1, db: Session = Depends(get_db)):
    days = max(1, min(days, 31))
    s = build_summary(db, days)
    s["written"], s["written_by"] = await written_summary(s)
    s["email_enabled"] = email_enabled()
    return s


# ================================================================== drafted messages

class DraftIn(BaseModel):
    kind: str = Field(..., pattern="^(missing_info|status_update)$")
    audience: str = Field("referrer", pattern="^(referrer|patient)$")


def _contact_for_referral(db: Session, r: Referral, audience: str):
    """Who to write to: the outside sender that started it, if we know them."""
    msg = db.query(InboxMessage).filter(InboxMessage.referral_id == r.id).first()
    sub = msg.submission if msg else None
    if audience == "patient":
        if sub and sub.submitter_type == "patient":
            return sub.submitter_name, sub.submitter_email
        return f"{r.patient.first_name} {r.patient.last_name}", None
    if sub:
        return sub.submitter_name or sub.submitter_org, sub.submitter_email
    return None, None


def _template_draft(kind, audience, org, ctx) -> tuple[str, str]:
    if kind == "missing_info":
        miss = ", ".join(ctx["missing"]) or "a few details"
        return (f"More information needed for your referral",
                f"Hello{(' ' + ctx['to_name']) if ctx.get('to_name') else ''},\n\nThank you for your referral"
                f"{' for ' + ctx['patient'] if ctx.get('patient') else ''}. Before we can arrange an appointment we need: {miss}.\n\n"
                f"Please reply to this message with those details, or send them through our referral form.\n\n"
                f"Thank you,\nReferral team, {org}")
    status_text = {
        "New": "has been received and is being set up",
        "Matching": "has been accepted and we are finding the right in-network specialist",
        "Scheduled": f"has been assigned to {ctx.get('provider') or 'a specialist'}; the office will contact the patient to book",
        "Completed": "is complete",
        "Overdue": "is taking longer than expected; we are working on it and will update you shortly",
    }[ctx["status"]]
    if audience == "patient":
        return ("Update on your specialist referral",
                f"Hello {ctx['patient_first']},\n\nYour {ctx['specialty'].lower()} referral {status_text}.\n\n"
                f"If you have questions, reply to this message{(' or call ' + ctx['phone']) if ctx.get('phone') else ''}.\n\n"
                f"Best wishes,\nReferral team, {org}")
    return (f"Referral update: {ctx['patient']}, {ctx['specialty']}",
            f"Hello{(' ' + ctx['to_name']) if ctx.get('to_name') else ''},\n\nYour {ctx['specialty'].lower()} referral for "
            f"{ctx['patient']} {status_text}.\n\nThank you,\nReferral team, {org}")


async def _write(kind, audience, org, ctx) -> tuple[str, str, str]:
    subject, body = _template_draft(kind, audience, org, ctx)
    if ai.provider() == "rules":
        return subject, body, "template"
    who = "the patient (plain, warm, no jargon, no clinical details beyond the specialty)" if audience == "patient" \
        else "the referring clinician or practice (brief and professional)"
    try:
        r = await ai.llm_call(
            f"You write short emails for the referral team at {org}, a specialty medical office. Write to {who}. Use only "
            "the facts given; never invent dates, times or clinical information, and give no medical advice. Reply with "
            'ONLY JSON: {"subject": string, "body": string}. Sign off as the referral team.',
            [{"role": "user", "content": json.dumps({"purpose": kind, "facts": ctx, "example": {"subject": subject, "body": body}})}],
            max_tokens=500)
        import re
        m = re.search(r"\{.*\}", ai._text_of(r), re.S)
        data = json.loads(m.group(0)) if m else {}
        if data.get("subject") and data.get("body"):
            return str(data["subject"])[:150], str(data["body"])[:3000], "claude"
    except (ai.AIUnavailable, ValueError):
        pass
    return subject, body, "template"


@router.post("/api/inbox/{message_id}/draft-message")
async def draft_for_inbox(message_id: str, payload: DraftIn, db: Session = Depends(get_db)):
    m = db.query(InboxMessage).filter(InboxMessage.id == message_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Inbox message not found")
    extra = json.loads(m.extracted or "{}")
    sub = m.submission
    to_name = (sub.submitter_name if sub else None) or (sub.submitter_org if sub else None)
    to_email = sub.submitter_email if sub else (m.sender if m.sender and "@" in m.sender else None)
    missing = [x.replace("patient not identified or not in the system", "the patient's full name and date of birth")
                .replace("specialty unclear", "which specialty the patient should see") for x in extra.get("missing", [])]
    if not missing:
        missing = ["the reason for referral and any recent test results"]
    ctx = {"to_name": to_name, "patient": f"{m.patient.first_name} {m.patient.last_name}" if m.patient else None,
           "missing": missing, "their_message": m.body[:600]}
    org = get_settings(db)["org_name"]
    subject, body, by = await _write("missing_info", "referrer", org, ctx)
    return {"to_name": to_name, "to_email": to_email, "subject": subject, "body": body, "written_by": by,
            "can_send": email_enabled() and bool(to_email), "email_enabled": email_enabled()}


@router.post("/api/referrals/{referral_id}/draft-message")
async def draft_for_referral(referral_id: str, payload: DraftIn, db: Session = Depends(get_db)):
    r = db.query(Referral).filter(Referral.id == referral_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Referral not found")
    to_name, to_email = _contact_for_referral(db, r, payload.audience)
    cfg = get_settings(db)
    ctx = {"to_name": to_name, "patient": f"{r.patient.first_name} {r.patient.last_name}", "patient_first": r.patient.first_name,
           "specialty": r.specialty_requested, "status": r.status.value,
           "provider": r.matched_provider.name if r.matched_provider else None, "phone": cfg.get("contact_phone")}
    subject, body, by = await _write("status_update", payload.audience, cfg["org_name"], ctx)
    return {"to_name": to_name, "to_email": to_email, "subject": subject, "body": body, "written_by": by,
            "can_send": email_enabled() and bool(to_email), "email_enabled": email_enabled()}


class SendIn(BaseModel):
    to_email: str = Field(..., max_length=200)
    subject: str = Field(..., max_length=200)
    body: str = Field(..., max_length=5000)
    referral_id: Optional[str] = None
    inbox_id: Optional[str] = None


@router.post("/api/messages/send")
def send_message(payload: SendIn, request: Request, db: Session = Depends(get_db)):
    if not email_enabled():
        raise HTTPException(status_code=400, detail="Email sending isn't set up on this server. Use 'Open in email' instead.")
    if "@" not in payload.to_email or "\n" in payload.to_email:
        raise HTTPException(status_code=400, detail="That email address doesn't look right")
    send_email(payload.to_email, payload.subject, payload.body)
    who = getattr(request.state, "user", {}).get("name", "a coordinator")
    if payload.referral_id:
        db.add(ReferralEvent(referral_id=payload.referral_id, event_type="MESSAGE_SENT",
                             detail=f"{who} emailed {payload.to_email}: {payload.subject}"))
        db.commit()
    return {"ok": True}


# ================================================================== email (optional)

def email_enabled() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def send_email(to: str, subject: str, body: str):
    msg = EmailMessage()
    msg["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USER", "referrals@localhost"))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    try:
        with smtplib.SMTP(host, port, timeout=15) as s:
            if port != 25:
                s.starttls()
            if os.getenv("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
            s.send_message(msg)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The email server refused the message ({type(e).__name__})")


async def daily_summary_loop(poll_seconds: int = 300):
    """Emails the daily summary to admins once a day at DAILY_SUMMARY_HOUR (UTC), if email is set up.
    A row in app_settings records the last date sent, so several pods never send it twice."""
    hour = int(os.getenv("DAILY_SUMMARY_HOUR", "13"))
    while True:
        await asyncio.sleep(poll_seconds)
        if not email_enabled() or datetime.utcnow().hour != hour:
            continue
        db = SessionLocal()
        try:
            today = datetime.utcnow().strftime("%Y-%m-%d")
            claimed = db.execute(
                AppSetting.__table__.update().where(AppSetting.key == "summary_last_sent")
                .where(AppSetting.value != json.dumps(today)).values(value=json.dumps(today)))
            if claimed.rowcount == 0:
                if db.query(AppSetting).filter(AppSetting.key == "summary_last_sent").first():
                    db.rollback()
                    continue
                db.add(AppSetting(key="summary_last_sent", value=json.dumps(today)))
            db.commit()
            s = build_summary(db, 1)
            text, _ = await written_summary(s)
            org = get_settings(db)["org_name"]
            for u in db.query(User).filter(User.role == "admin", User.active.is_(True)).all():
                try:
                    send_email(u.email, f"{org}: referral summary for {today}", text)
                except HTTPException:
                    pass
        except Exception as e:  # never let the loop die
            print(f"[summary] failed: {e}")
        finally:
            db.close()


# ================================================================== preferences and capacity

class PreferenceIn(BaseModel):
    language: Optional[str] = Field(None, max_length=40)
    provider_gender: Optional[str] = Field(None, pattern="^(female|male|)$")
    max_distance_km: Optional[int] = Field(None, ge=1, le=1000)
    telehealth_ok: bool = False
    notes: Optional[str] = Field(None, max_length=300)


def _pref_out(p: PatientPreference | None) -> dict:
    if not p:
        return {"language": None, "provider_gender": None, "max_distance_km": None, "telehealth_ok": False, "notes": None}
    return {"language": p.language, "provider_gender": p.provider_gender, "max_distance_km": p.max_distance_km,
            "telehealth_ok": bool(p.telehealth_ok), "notes": p.notes}


@router.get("/api/patients/{patient_id}/preferences")
def get_preferences(patient_id: str, db: Session = Depends(get_db)):
    return _pref_out(db.query(PatientPreference).filter(PatientPreference.patient_id == patient_id).first())


@router.put("/api/patients/{patient_id}/preferences")
def put_preferences(patient_id: str, payload: PreferenceIn, db: Session = Depends(get_db)):
    if not db.query(Patient).filter(Patient.id == patient_id).first():
        raise HTTPException(status_code=404, detail="Patient not found")
    p = db.query(PatientPreference).filter(PatientPreference.patient_id == patient_id).first()
    if not p:
        p = PatientPreference(patient_id=patient_id)
        db.add(p)
    p.language = (payload.language or "").strip() or None
    p.provider_gender = payload.provider_gender or None
    p.max_distance_km = payload.max_distance_km
    p.telehealth_ok = payload.telehealth_ok
    p.notes = payload.notes
    p.updated_at = datetime.utcnow()
    db.commit()
    return _pref_out(p)


@router.post("/api/referrals/{referral_id}/rematch")
async def rematch(referral_id: str, request: Request, db: Session = Depends(get_db)):
    """Find a provider again (after preferences, networks or capacity changed)."""
    from queue_worker import enqueue_job
    r = db.query(Referral).filter(Referral.id == referral_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Referral not found")
    if r.status == ReferralStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="This referral is complete")
    who = getattr(request.state, "user", {}).get("name", "a coordinator")
    old = r.matched_provider.name if r.matched_provider else None
    r.matched_provider_id, r.status = None, ReferralStatus.MATCHING
    db.add(ReferralEvent(referral_id=r.id, event_type="REMATCH_REQUESTED",
                         detail=f"{who} asked for a new match" + (f" (was {old})" if old else "") + "."))
    db.commit()
    await enqueue_job({"type": "MATCH_REFERRAL", "referral_id": r.id})
    return {"ok": True}
