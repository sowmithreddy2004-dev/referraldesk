"""The ReferralDesk assistant: ask questions about anything in the app and get things done.

Two kinds of tools:
  * Look-up tools answer straight away (stats, referrals, inbox, patients, partners, channels).
  * Change tools never act directly. They store a proposed ChatAction and the chat shows a
    Confirm button; only a signed-in person pressing it runs the change. This keeps the model
    (or a misread sentence) from changing anything on its own.

It runs with Claude when an AI provider is configured, and with a rule-based reader otherwise,
so every feature also works on a site with no AI key.
"""
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

import ai
from auth import current_user
from database import get_db
from matching import explain_providers
from models import (ChatAction, ExternalSubmission, InboxMessage, Patient, Referral, ReferralEvent,
                    ReferralPartner, ReferralStatus)
from referral_service import create_referral_record

router = APIRouter()

SPECIALTIES = ai.SPECIALTIES
STATUSES = ["New", "Matching", "Scheduled", "Completed", "Overdue"]
VIEWS = {"inbox": "inbox", "referrals": "referrals", "board": "referrals", "table": "referrals",
         "channels": "channels", "partners": "channels", "get referrals": "channels", "form": "channels"}


# ================================================================== look-ups

def _name(p) -> str:
    return f"{p.first_name} {p.last_name}"


def find_patients(db: Session, text: str | None) -> list[Patient]:
    """Patients mentioned in text, best match first (full name beats a single name)."""
    if not text:
        return []
    low = text.lower()
    pts = db.query(Patient).all()
    full = [p for p in pts if re.search(rf"\b{re.escape(p.first_name.lower())}\b", low)
            and re.search(rf"\b{re.escape(p.last_name.lower())}\b", low)]
    if full:
        return full
    return [p for p in pts if re.search(rf"\b{re.escape(p.first_name.lower())}\b", low)
            or re.search(rf"\b{re.escape(p.last_name.lower())}\b", low)]


def _one_patient(db, name):
    hits = find_patients(db, name)
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, f"I couldn't find a patient called {name}."
    return None, "More than one patient matches: " + ", ".join(_name(p) for p in hits) + ". Which one?"


def _sla(r: Referral) -> str:
    if r.status in (ReferralStatus.SCHEDULED, ReferralStatus.COMPLETED) or not r.sla_due_at:
        return ""
    h = (r.sla_due_at - datetime.utcnow()).total_seconds() / 3600
    return f"{abs(round(h))}h late" if h < 0 else f"due in {round(h)}h"


def _ref_out(r: Referral) -> dict:
    return {"id": r.id, "patient": _name(r.patient), "specialty": r.specialty_requested, "status": r.status.value,
            "provider": r.matched_provider.name if r.matched_provider else None, "due": _sla(r),
            "created": r.created_at.isoformat() + "Z"}


def tool_get_stats(db, **_):
    rows = db.query(Referral).all()
    by = {}
    for r in rows:
        by[r.status.value] = by.get(r.status.value, 0) + 1
    late = sum(1 for r in rows if _sla(r).endswith("late") or r.status == ReferralStatus.OVERDUE)
    review = db.query(InboxMessage).filter(InboxMessage.status == "Needs review").count()
    emergent = db.query(InboxMessage).filter(InboxMessage.status == "Needs review", InboxMessage.urgency == "Emergent").count()
    return {"total_referrals": len(rows), "by_status": by, "late": late,
            "inbox_needs_review": review, "inbox_emergent": emergent}


def tool_search_referrals(db, status=None, specialty=None, patient_name=None, due_soon=False, **_):
    q = db.query(Referral)
    if status:
        st = str(status).title()
        if st not in STATUSES:
            return {"error": f"status must be one of {STATUSES}"}
        q = q.filter(Referral.status == ReferralStatus(st))
    if specialty:
        q = q.filter(Referral.specialty_requested.ilike(f"%{specialty}%"))
    rows = q.order_by(Referral.created_at.desc()).limit(200).all()
    if patient_name:
        ids = {p.id for p in find_patients(db, patient_name)}
        rows = [r for r in rows if r.patient_id in ids]
    if due_soon:
        now = datetime.utcnow()
        rows = [r for r in rows if r.status not in (ReferralStatus.SCHEDULED, ReferralStatus.COMPLETED)
                and r.sla_due_at and (r.sla_due_at - now).total_seconds() < 86400]
        rows.sort(key=lambda r: r.sla_due_at)
    return {"count": len(rows), "referrals": [_ref_out(r) for r in rows[:15]]}


def tool_referral_details(db, patient_name=None, specialty=None, **_):
    p, err = _one_patient(db, patient_name)
    if err:
        return {"error": err}
    rows = [r for r in p.referrals if not specialty or r.specialty_requested.lower() == str(specialty).lower()]
    rows.sort(key=lambda r: r.created_at, reverse=True)
    return {"patient": _name(p), "date_of_birth": p.date_of_birth,
            "insurance": f"{p.insurance_plan.name} ({p.insurance_plan.network_id})" if p.insurance_plan else None,
            "referrals": [{**_ref_out(r), "last_events": [f"{e.event_type}: {e.detail}" for e in r.events[-3:]]}
                          for r in rows[:8]]}


def tool_list_inbox(db, status="Needs review", source=None, **_):
    q = db.query(InboxMessage)
    if status and status != "all":
        q = q.filter(InboxMessage.status == status)
    if source:
        q = q.filter(InboxMessage.source == source)
    items = q.order_by(InboxMessage.received_at.desc()).limit(30).all()
    order = {"Emergent": 0, "Urgent": 1}
    items.sort(key=lambda m: order.get(m.urgency, 2))
    out = []
    for m in items[:15]:
        extra = json.loads(m.extracted or "{}")
        out.append({"inbox_id": m.id, "source": m.source, "sender": m.sender,
                    "patient": _name(m.patient) if m.patient else None, "specialty": m.specialty,
                    "urgency": m.urgency, "status": m.status, "summary": extra.get("summary"),
                    "flags": extra.get("flags", []), "ready_to_approve": _ready(m)})
    return {"count": q.count(), "items": out}


def _ready(m: InboxMessage) -> bool:
    extra = json.loads(m.extracted or "{}")
    return bool(m.status == "Needs review" and m.patient_id and m.specialty and m.urgency != "Emergent"
                and not extra.get("duplicate_of"))


def tool_explain_matching(db, patient_name=None, specialty=None, **_):
    p, err = _one_patient(db, patient_name)
    if err:
        return {"error": err}
    if specialty not in SPECIALTIES:
        return {"error": "specialty must be one of " + ", ".join(SPECIALTIES)}
    return {"patient": _name(p), **explain_providers(db, p, specialty)}


def tool_find_patient(db, name=None, **_):
    hits = find_patients(db, name)
    return {"patients": [{"name": _name(p), "date_of_birth": p.date_of_birth,
                          "insurance": p.insurance_plan.name if p.insurance_plan else None,
                          "open_referrals": sum(1 for r in p.referrals if r.status != ReferralStatus.COMPLETED)}
                         for p in hits[:10]]}


def tool_list_partners(db, **_):
    return {"partners": [{"name": p.name, "active": bool(p.active), "trusted": bool(p.trusted),
                          "submissions": p.submissions or 0,
                          "last_used": p.last_used_at.isoformat() + "Z" if p.last_used_at else None}
                         for p in db.query(ReferralPartner).all()]}


def tool_intake_summary(db, **_):
    by = {}
    for m in db.query(InboxMessage).all():
        by[m.source] = by.get(m.source, 0) + 1
    statuses = {}
    for m in db.query(InboxMessage).all():
        statuses[m.status] = statuses.get(m.status, 0) + 1
    return {"requests_by_channel": by, "requests_by_outcome": statuses,
            "outside_submissions": db.query(ExternalSubmission).count()}


# ================================================================== proposals (need Confirm)

def _propose(db, user, kind, params, summary):
    a = ChatAction(kind=kind, params=json.dumps(params), summary=summary, status="proposed",
                   created_by=user["id"] if user else None)
    db.add(a)
    db.commit()
    return {"proposed": True, "action_id": a.id, "summary": summary,
            "note": "Nothing has changed yet. The user must press Confirm in the chat."}


def _open_ref(db, patient, specialty=None):
    rows = [r for r in patient.referrals if r.status != ReferralStatus.COMPLETED
            and (not specialty or r.specialty_requested == specialty)]
    rows.sort(key=lambda r: r.created_at, reverse=True)
    return rows


def _inbox_for(db, inbox_id=None, patient_name=None):
    if inbox_id:
        m = db.query(InboxMessage).filter(InboxMessage.id == inbox_id).first()
        return (m, None) if m else (None, "That inbox item doesn't exist.")
    q = db.query(InboxMessage).filter(InboxMessage.status == "Needs review").order_by(InboxMessage.received_at.desc())
    if patient_name in (None, "", "next", "first"):
        m = next((x for x in q.all() if _ready(x)), None) or q.first()
        return (m, None) if m else (None, "Nothing is waiting in the inbox.")
    ids = {p.id for p in find_patients(db, patient_name)}
    hits = [x for x in q.all() if x.patient_id in ids]
    if not hits:
        return None, f"No inbox request waiting for {patient_name}."
    return hits[0], None


def tool_create_referral(db, user=None, patient_name=None, specialty=None, notes=None, urgency="Routine", **_):
    p, err = _one_patient(db, patient_name)
    if err:
        return {"error": err}
    if specialty not in SPECIALTIES:
        return {"error": "Which specialty? " + ", ".join(SPECIALTIES)}
    urgency = urgency if urgency in ("Routine", "Urgent", "Emergent") else "Routine"
    dup = _open_ref(db, p, specialty)
    summary = f"Create a {specialty} referral for {_name(p)}" + (f" ({urgency.lower()})" if urgency != "Routine" else "")
    if dup:
        summary += f". Note: they already have an open {specialty} referral ({dup[0].status.value})"
    return _propose(db, user, "create_referral",
                    {"patient_id": p.id, "specialty": specialty, "notes": notes, "urgency": urgency}, summary)


def tool_approve_inbox(db, user=None, inbox_id=None, patient_name=None, specialty=None, **_):
    m, err = _inbox_for(db, inbox_id, patient_name)
    if err:
        return {"error": err}
    if m.status != "Needs review":
        return {"error": f"That request is already {m.status.lower()}."}
    spec = specialty if specialty in SPECIALTIES else m.specialty
    if not m.patient_id or not spec:
        return {"error": "That request is missing the patient or specialty. Open it in the inbox to fill them in.",
                "inbox_id": m.id}
    summary = f"Approve the {spec} request for {_name(m.patient)} from {m.sender or m.source} and create the referral"
    if m.urgency == "Emergent":
        summary += ". Warning: it is flagged as a possible emergency"
    return _propose(db, user, "approve_inbox", {"inbox_id": m.id, "specialty": spec}, summary)


def tool_approve_ready(db, user=None, **_):
    ready = [m for m in db.query(InboxMessage).filter(InboxMessage.status == "Needs review").all() if _ready(m)]
    if not ready:
        return {"error": "No inbox requests are ready: each needs a patient and specialty, no emergency flag and no duplicate."}
    names = ", ".join(f"{_name(m.patient)} ({m.specialty})" for m in ready[:6]) + ("…" if len(ready) > 6 else "")
    return _propose(db, user, "approve_ready", {"inbox_ids": [m.id for m in ready]},
                    f"Approve {len(ready)} ready inbox request{'s' if len(ready) != 1 else ''}: {names}")


def tool_dismiss_inbox(db, user=None, inbox_id=None, patient_name=None, **_):
    m, err = _inbox_for(db, inbox_id, patient_name)
    if err:
        return {"error": err}
    if m.status != "Needs review":
        return {"error": f"That request is already {m.status.lower()}."}
    who = _name(m.patient) if m.patient else "an unidentified patient"
    return _propose(db, user, "dismiss_inbox", {"inbox_id": m.id},
                    f"Dismiss the request about {who} from {m.sender or m.source}")


def tool_update_referral_status(db, user=None, patient_name=None, specialty=None, status=None, **_):
    st = str(status or "").title()
    if st not in STATUSES:
        return {"error": "Which status? " + ", ".join(STATUSES)}
    p, err = _one_patient(db, patient_name)
    if err:
        return {"error": err}
    rows = [r for r in p.referrals if not specialty or r.specialty_requested == specialty]
    rows = [r for r in rows if r.status.value != st]
    rows.sort(key=lambda r: (r.status == ReferralStatus.COMPLETED, -r.created_at.timestamp()))
    if not rows:
        return {"error": f"{_name(p)} has no {specialty + ' ' if specialty else ''}referral to change."}
    if len({r.specialty_requested for r in rows}) > 1 and not specialty:
        return {"error": f"{_name(p)} has referrals for " + ", ".join(sorted({r.specialty_requested for r in rows})) + ". Which one?"}
    r = rows[0]
    return _propose(db, user, "update_status", {"referral_id": r.id, "status": st},
                    f"Change {_name(p)}'s {r.specialty_requested} referral from {r.status.value} to {st}")


def tool_add_partner(db, user=None, name=None, contact_email=None, trusted=True, **_):
    if not name or len(name.strip()) < 2:
        return {"error": "What is the practice or hospital called?"}
    return _propose(db, user, "add_partner", {"name": name.strip(), "contact_email": contact_email, "trusted": bool(trusted)},
                    f"Add {name.strip()} as a {'trusted ' if trusted else ''}partner and issue them an API key")


def tool_set_partner(db, user=None, name=None, active=None, trusted=None, **_):
    hits = [p for p in db.query(ReferralPartner).all() if name and name.lower() in p.name.lower()]
    if len(hits) != 1:
        names = ", ".join(p.name for p in db.query(ReferralPartner).all())
        return {"error": f"Which partner? You have: {names}." if names else "You don't have any partners yet."}
    p = hits[0]
    change = {}
    words = []
    if active is not None:
        change["active"] = bool(active)
        words.append("switch on" if active else "switch off")
    if trusted is not None:
        change["trusted"] = bool(trusted)
        words.append("mark as trusted" if trusted else "always review requests from")
    if not change:
        return {"error": "Say whether to switch them on or off, or trust them or not."}
    return _propose(db, user, "set_partner", {"partner_id": p.id, **change}, f"{' and '.join(words).capitalize()} {p.name}")


def tool_list_providers(db, specialty=None, **_):
    from models import Provider
    q = db.query(Provider)
    if specialty:
        q = q.filter(Provider.specialty.ilike(f"%{specialty}%"))
    out = []
    for p in q.order_by(Provider.specialty, Provider.name).all():
        active = db.query(Referral).filter(Referral.matched_provider_id == p.id, Referral.status != ReferralStatus.COMPLETED).count()
        out.append({"name": p.name, "specialty": p.specialty, "networks": [n for n in p.network_ids.split(",") if n != "NONE"],
                    "availability": p.availability_score, "active_referrals": active})
    return {"providers": out}


def _pick_referral(db, patient_name, specialty=None, include_completed=False):
    p, err = _one_patient(db, patient_name)
    if err:
        return None, err
    rows = [r for r in p.referrals if (include_completed or r.status != ReferralStatus.COMPLETED)
            and (not specialty or r.specialty_requested.lower() == str(specialty).lower())]
    rows.sort(key=lambda r: r.created_at, reverse=True)
    if not rows:
        return None, f"{_name(p)} has no {specialty + ' ' if specialty else ''}referral{'' if include_completed else ' open'}."
    if len({r.specialty_requested for r in rows}) > 1 and not specialty:
        return None, f"{_name(p)} has referrals for " + ", ".join(sorted({r.specialty_requested for r in rows})) + ". Which one?"
    return rows[0], None


def tool_add_referral_note(db, user=None, patient_name=None, specialty=None, note=None, **_):
    if not note or not str(note).strip():
        return {"error": "What should the note say?"}
    r, err = _pick_referral(db, patient_name, specialty, include_completed=True)
    if err:
        return {"error": err}
    return _propose(db, user, "add_note", {"referral_id": r.id, "note": str(note).strip()[:1000]},
                    f"Add a note to {_name(r.patient)}'s {r.specialty_requested} referral: \u201c{str(note).strip()[:140]}\u201d")


def tool_assign_provider(db, user=None, patient_name=None, specialty=None, provider_name=None, **_):
    from models import Provider
    r, err = _pick_referral(db, patient_name, specialty)
    if err:
        return {"error": err}
    cands = [p for p in db.query(Provider).filter(Provider.specialty == r.specialty_requested).all()
             if provider_name and provider_name.lower().replace("dr.", "").strip() in p.name.lower()]
    if len(cands) != 1:
        names = ", ".join(p.name for p in db.query(Provider).filter(Provider.specialty == r.specialty_requested).all())
        return {"error": f"Which {r.specialty_requested} provider? Options: {names or 'none in the directory'}."}
    prov = cands[0]
    net = r.patient.insurance_plan.network_id if r.patient.insurance_plan else None
    warn = "" if net and net in prov.network_ids.split(",") else f" (note: {prov.name} is not in the patient's network {net or 'unknown'})"
    return _propose(db, user, "assign_provider", {"referral_id": r.id, "provider_id": prov.id},
                    f"Assign {prov.name} to {_name(r.patient)}'s {r.specialty_requested} referral and mark it Scheduled{warn}")


def tool_update_inbox_request(db, user=None, inbox_id=None, patient_name=None, set_patient=None, specialty=None, urgency=None, **_):
    m, err = _inbox_for(db, inbox_id, patient_name)
    if err:
        return {"error": err}
    if m.status != "Needs review":
        return {"error": f"That request is already {m.status.lower()}."}
    change, words = {"inbox_id": m.id}, []
    if set_patient:
        p, perr = _one_patient(db, set_patient)
        if perr:
            return {"error": perr}
        change["patient_id"] = p.id
        words.append(f"patient to {_name(p)}")
    if specialty:
        if specialty not in SPECIALTIES:
            return {"error": "Specialty must be one of " + ", ".join(SPECIALTIES)}
        change["specialty"] = specialty
        words.append(f"specialty to {specialty}")
    if urgency:
        if urgency not in ("Routine", "Urgent", "Emergent"):
            return {"error": "Urgency must be Routine, Urgent or Emergent"}
        change["urgency"] = urgency
        words.append(f"urgency to {urgency}")
    if not words:
        return {"error": "What should change: the patient, specialty or urgency?"}
    who = _name(m.patient) if m.patient else "an unidentified patient"
    return _propose(db, user, "update_inbox", change, f"On the request about {who} from {m.sender or m.source}, set {', '.join(words)}")


def tool_reopen_inbox(db, user=None, inbox_id=None, patient_name=None, **_):
    q = db.query(InboxMessage).filter(InboxMessage.status == "Dismissed").order_by(InboxMessage.handled_at.desc())
    if inbox_id:
        m = q.filter(InboxMessage.id == inbox_id).first()
    elif patient_name:
        ids = {p.id for p in find_patients(db, patient_name)}
        m = next((x for x in q.all() if x.patient_id in ids), None)
    else:
        m = q.first()
    if not m:
        return {"error": "No dismissed request matches that."}
    who = _name(m.patient) if m.patient else "an unidentified patient"
    return _propose(db, user, "reopen_inbox", {"inbox_id": m.id}, f"Put the dismissed request about {who} back in the inbox")


def tool_bulk_update_status(db, user=None, from_status=None, to_status=None, specialty=None, **_):
    fs, ts = str(from_status or "").title(), str(to_status or "").title()
    if fs not in STATUSES or ts not in STATUSES or fs == ts:
        return {"error": "Say which status to change from and to: " + ", ".join(STATUSES)}
    q = db.query(Referral).filter(Referral.status == ReferralStatus(fs))
    if specialty:
        q = q.filter(Referral.specialty_requested == specialty)
    rows = q.limit(100).all()
    if not rows:
        return {"error": f"No {specialty + ' ' if specialty else ''}referrals are {fs}."}
    return _propose(db, user, "bulk_status", {"referral_ids": [r.id for r in rows], "status": ts},
                    f"Change {len(rows)} {specialty + ' ' if specialty else ''}referral{'s' if len(rows) != 1 else ''} from {fs} to {ts}")


def tool_navigate(db, view=None, patient_name=None, specialty=None, **_):
    if patient_name:
        p, err = _one_patient(db, patient_name)
        if err:
            return {"error": err}
        rows = _open_ref(db, p, specialty) or sorted(p.referrals, key=lambda r: r.created_at, reverse=True)
        if rows:
            return {"navigate": {"referral_id": rows[0].id, "label": f"{_name(p)}, {rows[0].specialty_requested}"}}
        return {"error": f"{_name(p)} has no referrals."}
    v = VIEWS.get(str(view or "").lower())
    if not v:
        return {"error": "I can open the inbox, referrals or get-referrals screen."}
    return {"navigate": {"view": v, "label": {"inbox": "Inbox", "referrals": "Referrals", "channels": "Get referrals"}[v]}}


READ_TOOLS = {"get_stats": tool_get_stats, "search_referrals": tool_search_referrals,
              "referral_details": tool_referral_details, "list_inbox": tool_list_inbox,
              "explain_matching": tool_explain_matching, "find_patient": tool_find_patient,
              "list_partners": tool_list_partners, "intake_summary": tool_intake_summary, "navigate": tool_navigate,
              "list_providers": tool_list_providers}
CHANGE_TOOLS = {"create_referral": tool_create_referral, "approve_inbox": tool_approve_inbox,
                "approve_ready_inbox": tool_approve_ready, "dismiss_inbox": tool_dismiss_inbox,
                "update_referral_status": tool_update_referral_status, "add_partner": tool_add_partner,
                "set_partner": tool_set_partner, "add_referral_note": tool_add_referral_note,
                "assign_provider": tool_assign_provider, "update_inbox_request": tool_update_inbox_request,
                "reopen_inbox": tool_reopen_inbox, "bulk_update_status": tool_bulk_update_status}

_S = {"type": "string"}
TOOL_SCHEMAS = [
    {"name": "get_stats", "description": "Referral counts by status, how many are late, and how many inbox requests need review.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "search_referrals", "description": "Find referrals by status, specialty, patient name, or those due within a day.", "input_schema": {"type": "object", "properties": {"status": {"type": "string", "enum": STATUSES}, "specialty": _S, "patient_name": _S, "due_soon": {"type": "boolean"}}}},
    {"name": "referral_details", "description": "A patient's referrals with status, provider, due time and recent history.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": _S}, "required": ["patient_name"]}},
    {"name": "list_inbox", "description": "Inbox requests (default: those needing review), with flags and whether each is ready to approve.", "input_schema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["Needs review", "Auto-created", "Approved", "Dismissed", "all"]}, "source": _S}}},
    {"name": "explain_matching", "description": "Which providers are eligible for a patient and specialty, and why others are excluded.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": {"type": "string", "enum": SPECIALTIES}}, "required": ["patient_name", "specialty"]}},
    {"name": "find_patient", "description": "Look up patients by name.", "input_schema": {"type": "object", "properties": {"name": _S}, "required": ["name"]}},
    {"name": "list_partners", "description": "Outside partners that send referrals, and whether they are active and trusted.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "intake_summary", "description": "How many requests came in through each channel (form, email, fax, API...) and their outcomes.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "navigate", "description": "Open a screen (inbox, referrals, channels) or a patient's referral in the app.", "input_schema": {"type": "object", "properties": {"view": _S, "patient_name": _S, "specialty": _S}}},
    {"name": "create_referral", "description": "Create a referral for a patient.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": {"type": "string", "enum": SPECIALTIES}, "notes": _S, "urgency": {"type": "string", "enum": ["Routine", "Urgent", "Emergent"]}}, "required": ["patient_name", "specialty"]}},
    {"name": "approve_inbox", "description": "Approve one inbox request (by inbox_id or patient name, or 'next') and create its referral.", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": _S, "specialty": {"type": "string", "enum": SPECIALTIES}}}},
    {"name": "approve_ready_inbox", "description": "Approve every inbox request that is ready (patient and specialty known, no emergency flag, no duplicate).", "input_schema": {"type": "object", "properties": {}}},
    {"name": "dismiss_inbox", "description": "Dismiss an inbox request (it can be reopened later).", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": _S}}},
    {"name": "update_referral_status", "description": "Change a referral's status.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": _S, "status": {"type": "string", "enum": STATUSES}}, "required": ["patient_name", "status"]}},
    {"name": "add_partner", "description": "Add an outside practice or hospital as a partner with an API key.", "input_schema": {"type": "object", "properties": {"name": _S, "contact_email": _S, "trusted": {"type": "boolean"}}, "required": ["name"]}},
    {"name": "set_partner", "description": "Switch a partner on or off, or change whether they are trusted.", "input_schema": {"type": "object", "properties": {"name": _S, "active": {"type": "boolean"}, "trusted": {"type": "boolean"}}, "required": ["name"]}},
    {"name": "list_providers", "description": "Providers in the directory with specialty, insurance networks taken, availability and active referrals.", "input_schema": {"type": "object", "properties": {"specialty": _S}}},
    {"name": "add_referral_note", "description": "Add a note to a patient's referral (also recorded in its history).", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": _S, "note": _S}, "required": ["patient_name", "note"]}},
    {"name": "assign_provider", "description": "Assign a specific provider to a patient's referral and mark it Scheduled.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": _S, "provider_name": _S}, "required": ["patient_name", "provider_name"]}},
    {"name": "update_inbox_request", "description": "Correct an inbox request before approval: set its patient (set_patient), specialty or urgency.", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": {"type": "string", "description": "patient currently on the request, to find it"}, "set_patient": _S, "specialty": {"type": "string", "enum": SPECIALTIES}, "urgency": {"type": "string", "enum": ["Routine", "Urgent", "Emergent"]}}}},
    {"name": "reopen_inbox", "description": "Put a dismissed inbox request back for review.", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": _S}}},
    {"name": "bulk_update_status", "description": "Change the status of every referral with one status (optionally one specialty) to another.", "input_schema": {"type": "object", "properties": {"from_status": {"type": "string", "enum": STATUSES}, "to_status": {"type": "string", "enum": STATUSES}, "specialty": _S}, "required": ["from_status", "to_status"]}},
]

SYSTEM = (
    "You are the ReferralDesk assistant for referral coordinators at a specialty medical office, and you run the "
    "application for them. Whatever they ask, work it out with the tools: answer questions about referrals, the "
    "intake inbox, patients, providers, partners and channels; and carry out instructions such as approving or "
    "correcting inbox requests, creating referrals, changing statuses (one or in bulk), assigning providers, adding "
    "notes, and managing partners. Chain several tools when a request needs it (for example look up the inbox, then "
    "approve the right items). Use tools for every fact and never invent patients, referrals or providers. If a "
    "request is ambiguous (two patients match, or no specialty given), ask one short question instead of guessing. "
    "{mode} "
    "You do administrative logistics only and never give medical advice or diagnoses; if something sounds like an "
    "emergency, say plainly that the patient should be directed to urgent or emergency care. "
    "Answer in short plain sentences or a short list, and name the patients and referrals you acted on. "
    "Today is {today}. You are helping {user}. {snapshot}"
)
AUTO_TEXT = ("Change tools apply immediately: when a tool returns done, report what was done in one sentence. If it "
             "returns an error, explain it and suggest the fix.")
CONFIRM_TEXT = ("Change tools only propose: after calling one, tell the user in one short sentence what will happen and "
                "that they need to press Confirm.")


# ================================================================== running a turn

class ChatIn(BaseModel):
    message: str
    history: list[dict] = []


async def _run(db, user, name, args, actions, auto=False):
    args = dict(args or {})
    try:
        if name in CHANGE_TOOLS:
            res = CHANGE_TOOLS[name](db, user=user, **args)
            if not res.get("proposed"):
                return res
            if auto:
                act = db.query(ChatAction).filter(ChatAction.id == res["action_id"]).first()
                out = await apply_action(db, act, user)
                actions.append({"type": "done", "id": act.id, "summary": res["summary"], "ok": act.status == "done",
                                "text": out["text"], "secret": out.get("secret")})
                if out.get("navigate"):
                    actions.append({"type": "navigate", **out["navigate"]})
                return {"done": act.status == "done", "what": res["summary"], "result": out["text"]}
            actions.append({"type": "confirm", "id": res["action_id"], "summary": res["summary"]})
            return res
        fn = READ_TOOLS.get(name)
        res = fn(db, **args) if fn else {"error": f"unknown tool {name}"}
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    if res.get("navigate"):
        actions.append({"type": "navigate", **res["navigate"]})
    for r in (res.get("referrals") or [])[:5]:
        if isinstance(r, dict) and r.get("id"):
            actions.append({"type": "navigate", "referral_id": r["id"], "label": f"{r['patient']}, {r['specialty']}"})
    return res


def _snapshot(db) -> str:
    s = tool_get_stats(db)
    by = ", ".join(f"{k}: {v}" for k, v in s["by_status"].items()) or "none"
    return (f"Right now: {s['total_referrals']} referrals ({by}); {s['late']} late; "
            f"{s['inbox_needs_review']} inbox requests need review ({s['inbox_emergent']} possible emergencies).")


async def chat(db: Session, user: dict, message: str, history: list[dict]) -> dict:
    from settings import get_settings
    actions: list[dict] = []
    auto = bool(get_settings(db).get("assistant_auto_apply", True))
    ai_error = None
    if ai.provider() != "rules":
        msgs = [{"role": h["role"], "content": h["content"]} for h in history[-10:]
                if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str) and h["content"]]
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        msgs.append({"role": "user", "content": message[:3000]})
        system = SYSTEM.format(today=datetime.utcnow().strftime("%A %d %B %Y"), user=user.get("name", "a coordinator"),
                               mode=AUTO_TEXT if auto else CONFIRM_TEXT, snapshot=_snapshot(db))
        try:
            for _ in range(6):
                resp = await ai.llm_call(system, msgs, tools=TOOL_SCHEMAS, max_tokens=800)
                uses = [b for b in resp.get("content", []) if b.get("type") == "tool_use"]
                if not uses:
                    return {"reply": ai._text_of(resp).strip() or "Done.", "actions": _dedupe(actions), "mode": "claude", "auto_apply": auto}
                msgs.append({"role": "assistant", "content": resp["content"]})
                msgs.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": u["id"],
                     "content": json.dumps(await _run(db, user, u["name"], u.get("input"), actions, auto), default=str)}
                    for u in uses]})
            return {"reply": "That took more steps than I can do in one go. Here's what I finished; ask me to continue.",
                    "actions": _dedupe(actions), "mode": "claude", "auto_apply": auto}
        except ai.AIUnavailable as e:
            ai_error = str(e)
            if any(x["type"] == "done" for x in actions):  # some changes already happened: report them
                return {"reply": f"I made some changes, then lost the connection to Claude ({ai_error}).",
                        "actions": _dedupe(actions), "mode": "claude", "auto_apply": auto}
            actions.clear()
    out = await rules_chat(db, user, message, actions, auto)
    out["auto_apply"] = auto
    if ai_error:
        out["ai_error"] = ai_error
    return out


def _dedupe(actions):
    seen, out = set(), []
    for a in actions:
        k = (a["type"], a.get("id"), a.get("referral_id"), a.get("view"))
        if k not in seen:
            seen.add(k)
            out.append(a)
    return out[:12]


# ================================================================== rule-based reader (no AI key)

HELP = ("Here's what I can do:\n"
        "• Answer: \"summary\", \"what's in the inbox?\", \"which referrals are overdue?\", \"due soon\", "
        "\"show Maria Gonzalez\", \"why is Aisha's orthopedics referral stuck?\", \"where are requests coming from?\", \"list partners\"\n"
        "• Do: \"refer Daniel Okafor to endocrinology, urgent\", \"approve Wen Zhao\", \"approve all ready\", "
        "\"dismiss the next one\", \"reopen Aisha's request\", \"mark Maria's cardiology referral completed\", "
        "\"mark all scheduled referrals completed\", \"assign Dr. Kim to Daniel's cardiology referral\", "
        "\"add a note to Maria's referral: prefers mornings\", \"add partner Lakeview Clinic\", \"list providers\"\n"
        "• Go: \"open the inbox\", \"open Maria Gonzalez\"")


async def rules_chat(db, user, message, actions, auto=False):
    low = message.lower().strip()
    pts = find_patients(db, message)
    patient = pts[0] if len(pts) == 1 else None
    pname = _name(patient) if patient else None
    spec, _ = ai._rule_specialty(message)
    if not spec:
        spec = next((s for s in SPECIALTIES if s.lower()[:6] in low), None)
    status = next((s for s in STATUSES if re.search(rf"\b{s.lower()}\b", low)), None)
    if not status and re.search(r"\b(complete|done|finished)\b", low):
        status = "Completed"
    async def run(tool, **kw):
        return await _run(db, user, tool, kw, actions, auto)

    def reply(text):
        return {"reply": text, "actions": _dedupe(actions), "mode": "rules"}

    def proposed(res):
        if res.get("error"):
            return reply(res["error"])
        if "done" in res:
            return reply(res["result"])
        return reply("Check this and press Confirm to go ahead:")

    if len(pts) > 1 and not re.search(r"\b(all|every)\b", low):
        names = ", ".join(_name(p) for p in pts[:5])
        if re.search(r"\b(refer|approve|dismiss|mark|set|change|open|show|why)\b", low):
            return reply(f"Which patient do you mean: {names}?")

    if re.fullmatch(r"(help|\?|what can you do\??|hi|hello|hey)", low):
        return reply(HELP)

    # ---- partners
    if "partner" in low:
        m = re.search(r"(?:add|create|new|register)\s+(?:a\s+)?(?:new\s+)?partner\s*(?:called|named|:)?\s*(.+)", message, re.I)
        if m:
            name = re.sub(r"\s*(,|as)\s*(not )?trusted.*$", "", m.group(1)).strip(" .")
            return proposed(await run("add_partner", name=name, trusted="not trusted" not in low and "untrusted" not in low))
        m = re.search(r"partner\s+(?:called|named)?\s*([\w .&'-]+)", message, re.I)
        target = m.group(1).strip(" .") if m else None
        if target:
            target = re.sub(r"\b(off|on|as|to|trusted|untrusted)\b.*$", "", target, flags=re.I).strip() or target
        if re.search(r"\b(switch|turn) off|disable|deactivate|block|stop\b", low):
            return proposed(await run("set_partner", name=target, active=False))
        if re.search(r"\b(switch|turn) on|enable|activate|reactivate\b", low):
            return proposed(await run("set_partner", name=target, active=True))
        if re.search(r"\buntrust|not trusted|always review\b", low):
            return proposed(await run("set_partner", name=target, trusted=False))
        if re.search(r"\btrust", low) and target:
            return proposed(await run("set_partner", name=target, trusted=True))
        res = await run("list_partners")
        if not res["partners"]:
            return reply("No partners yet. Say \"add partner <name>\" to add one.")
        lines = [f"• {p['name']}: {'on' if p['active'] else 'off'}, {'trusted' if p['trusted'] else 'always reviewed'}, {p['submissions']} sent"
                 for p in res["partners"]]
        return reply("Partners:\n" + "\n".join(lines))

    # ---- navigation
    m = re.match(r"^(?:please\s+)?(?:go to|open|show me|take me to|switch to)\s+(?:the\s+)?(.+?)[.!]?$", low)
    if m:
        target = m.group(1)
        if patient:
            res = await run("navigate", patient_name=pname, specialty=spec)
            return reply(res.get("error") or f"Opening {res['navigate']['label']}.")
        for k in VIEWS:
            if target.startswith(k):
                res = await run("navigate", view=k)
                return reply(f"Opening {res['navigate']['label']}.")

    # ---- bulk status change: "mark all scheduled cardiology referrals as completed"
    if re.search(r"\b(all|every)\b", low) and re.search(r"\b(mark|set|move|change|update|make)\b", low):
        found = sorted(((m.start(), st) for st in STATUSES for m in re.finditer(rf"\b{st.lower()}\b", low)))
        if re.search(r"\b(complete|done|finished)\b", low) and not any(st == "Completed" for _, st in found):
            found.append((len(low), "Completed"))
        if len(found) >= 2:
            return proposed(await run("bulk_update_status", from_status=found[0][1], to_status=found[-1][1], specialty=spec))

    # ---- notes: "add a note to Maria's cardiology referral: called patient, prefers mornings"
    m = re.search(r"\b(?:add (?:a )?note|note)\b(?:.*?(?::|\bthat\b|\bsaying\b))\s*(.+)$", message, re.I)
    if m and patient:
        return proposed(await run("add_referral_note", patient_name=pname, specialty=spec, note=m.group(1).strip()))

    # ---- assign a provider: "assign Dr. Kim to Daniel's cardiology referral"
    m = re.search(r"\b(?:assign|book (?:with|to)|schedule (?:with|to)|give (?:it )?to|send to)\s+(?:dr\.?\s+|doctor\s+)?([a-z][a-z' -]*?)(?=\s+(?:to|for|on|as)\b|[,.]|$)", low)
    if m and patient and re.search(r"\b(assign|dr\.?|doctor)\b", low):
        prov = m.group(1)
        for w in (patient.first_name.lower(), patient.last_name.lower()):
            prov = prov.replace(w, "").strip()
        return proposed(await run("assign_provider", patient_name=pname, specialty=spec, provider_name=prov or m.group(1)))

    # ---- reopen a dismissed request
    if re.search(r"\b(reopen|re-open|undismiss|restore|bring back|undo dismiss)\b", low):
        return proposed(await run("reopen_inbox", patient_name=pname))

    # ---- correct an inbox request: "set the request from Lakeview to dermatology, urgent"
    if re.search(r"\b(request|inbox item|message)\b", low) and re.search(r"\b(set|change|make|correct|update|fix)\b", low):
        urg = next((u for u in ("Emergent", "Urgent", "Routine") if u.lower() in low), None)
        target = None
        m2 = re.search(r"\bpatient (?:to|is|should be)\s+(.+?)(?:[,.]|$)", message, re.I)
        if m2:
            target = m2.group(1)
        return proposed(await run("update_inbox_request", patient_name=None if target else pname, set_patient=target,
                                  specialty=spec, urgency=urg))

    # ---- inbox actions
    if re.search(r"\bapprove (all|every|everything|the ready|all the ready|ready)\b", low):
        return proposed(await run("approve_ready_inbox"))
    if re.search(r"\b(approve|accept)\b", low):
        return proposed(await run("approve_inbox", patient_name=pname or ("next" if re.search(r"\b(next|first|top)\b", low) else None), specialty=spec))
    if re.search(r"\b(dismiss|reject|decline)\b", low):
        return proposed(await run("dismiss_inbox", patient_name=pname or "next"))

    # ---- status change
    if status and patient and re.search(r"\b(mark|set|move|change|update|make)\b", low):
        return proposed(await run("update_referral_status", patient_name=pname, specialty=spec, status=status))

    # ---- create a referral
    if re.search(r"\b(refer|book|create|need(?:s)? to see|see an?|send)\b", low) and (patient or spec) \
            and not re.search(r"\b(why|which|how many|list|show)\b", low):
        if not patient:
            return reply("Which patient is this referral for?")
        if not spec:
            return reply(f"Which specialty for {pname}? ({', '.join(SPECIALTIES)})")
        return proposed(await run("create_referral", patient_name=pname, specialty=spec, notes=message,
                            urgency=ai._rule_urgency(message)))

    # ---- why stuck / matching
    if re.search(r"\b(why|stuck|explain|no match|match)\b", low) and patient and spec:
        r = await run("explain_matching", patient_name=pname, specialty=spec)
        if r.get("error"):
            return reply(r["error"])
        ok = [c for c in r["candidates"] if c["in_network"]]
        if ok:
            return reply(f"{pname} ({r['patient_network']}) has {len(ok)} in-network {spec} provider(s); the best is {ok[0]['provider']}.")
        return reply(f"{pname}'s plan is in network {r.get('patient_network')}, and no {spec} provider accepts it, so the referral stays in Matching. "
                     "Options: add an in-network provider, or ask the patient about out-of-network care.")

    # ---- providers
    if re.search(r"\b(providers?|doctors?|specialists?)\b", low) and not patient:
        res = await run("list_providers", specialty=spec)
        if not res["providers"]:
            return reply("No providers in the directory yet. Add real ones on the Providers screen.")
        lines = [f"• {p['name']} ({p['specialty']}): networks {', '.join(p['networks']) or 'none'}, availability {p['availability']}/10, {p['active_referrals']} active"
                 for p in res["providers"][:12]]
        return reply("Providers:\n" + "\n".join(lines))

    # ---- inbox questions
    if re.search(r"\b(inbox|waiting|to review|needs? review|pending|incoming)\b", low):
        res = await run("list_inbox")
        if not res["count"]:
            return reply("Nothing is waiting in the inbox.")
        lines = []
        for i in res["items"][:8]:
            tag = " ⚠ possible emergency" if i["urgency"] == "Emergent" else (" (urgent)" if i["urgency"] == "Urgent" else "")
            ready = " · ready" if i["ready_to_approve"] else ""
            lines.append(f"• {i['patient'] or 'Unknown patient'}, {i['specialty'] or 'specialty unclear'}{tag}, via {i['source'].replace('_', ' ')}{ready}")
        actions.append({"type": "navigate", "view": "inbox", "label": "Open inbox"})
        return reply(f"{res['count']} request(s) need review:\n" + "\n".join(lines) +
                     ("\nSay \"approve all ready\" to approve the ready ones." if any(i["ready_to_approve"] for i in res["items"]) else ""))

    # ---- channels
    if re.search(r"\b(channel|channels|source|sources|coming from|website|online form|web form|where .* from)\b", low):
        res = await run("intake_summary")
        parts = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(res["requests_by_channel"].items(), key=lambda kv: -kv[1])) or "none yet"
        outcome = ", ".join(f"{k.lower()}: {v}" for k, v in res["requests_by_outcome"].items())
        return reply(f"Requests by channel: {parts}. Outcomes: {outcome or 'none yet'}.")

    # ---- lists by due time / status
    if re.search(r"\b(due soon|due today|due within|about to be late|at risk)\b", low):
        res = await run("search_referrals", due_soon=True, specialty=spec)
        if not res["count"]:
            return reply("Nothing is due within the next day.")
        return reply(f"{res['count']} due within a day:\n" + "\n".join(f"• {r['patient']}, {r['specialty']}: {r['due']}" for r in res["referrals"][:8]))
    if status and not patient:
        res = await run("search_referrals", status=status, specialty=spec)
        if not res["count"]:
            return reply(f"No {spec + ' ' if spec else ''}referrals are {status.lower()}.")
        names = ", ".join(f"{x['patient']} ({x['specialty']})" for x in res["referrals"][:6])
        return reply(f"{res['count']} referral(s) are {status}: {names}{'…' if res['count'] > 6 else ''}.")

    # ---- a patient
    if patient:
        res = await run("referral_details", patient_name=pname, specialty=spec)
        if not res["referrals"]:
            return reply(f"{pname} (born {res['date_of_birth']}, {res['insurance'] or 'no insurance on file'}) has no referrals yet. "
                         f"Say \"refer {patient.first_name} to …\" to create one.")
        lines = [f"• {r['specialty']}: {r['status']}" + (f", {r['provider']}" if r["provider"] else "") + (f", {r['due']}" if r["due"] else "")
                 for r in res["referrals"]]
        return reply(f"{pname} ({res['insurance'] or 'no insurance on file'}):\n" + "\n".join(lines))

    # ---- overview
    if re.search(r"\b(how many|stats|summary|overview|status|board|today|how are we|dashboard)\b", low):
        s = await run("get_stats")
        parts = ", ".join(f"{k.lower()}: {v}" for k, v in s["by_status"].items()) or "no referrals yet"
        text = f"{s['total_referrals']} referrals ({parts}). {s['late']} late. {s['inbox_needs_review']} inbox request(s) need review"
        text += f", {s['inbox_emergent']} flagged as possible emergencies." if s["inbox_emergent"] else "."
        return reply(text)

    s = await run("get_stats")
    return reply(f"I'm not sure what you'd like me to do with that. Right now there are {s['inbox_needs_review']} inbox "
                 f"request(s) to review and {s['late']} late referral(s).\n\n" + HELP +
                 "\n\nTip: an admin can connect Claude in Settings, so I understand any wording.")


# ================================================================== endpoints

@router.post("/api/chat")
async def chat_endpoint(payload: ChatIn, request: Request, db: Session = Depends(get_db),
                        user: dict = Depends(current_user)):
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="message is required")
    return await chat(db, user, payload.message, payload.history)


async def _execute(db: Session, a: ChatAction, user: dict) -> dict:
    import inbox_routes
    import external_intake
    p = json.loads(a.params)
    who = user.get("name", "a coordinator")
    if a.kind == "create_referral":
        patient = db.query(Patient).filter(Patient.id == p["patient_id"]).first()
        note = (p.get("notes") or "") + (f" (urgency: {p['urgency']})" if p.get("urgency", "Routine") != "Routine" else "")
        r = await create_referral_record(db, patient, p["specialty"], note.strip() or None, origin=f"assistant, confirmed by {who}")
        return {"text": f"Created the {p['specialty']} referral for {_name(patient)}. Matching has started.",
                "navigate": {"referral_id": r.id, "label": "Open referral"}}
    if a.kind == "approve_inbox":
        out = await inbox_routes.approve(p["inbox_id"], inbox_routes.ApproveIn(specialty=p.get("specialty")), db)
        return {"text": f"Approved. Referral created for {out['patient_name']}.",
                "navigate": {"referral_id": out["referral_id"], "label": "Open referral"}}
    if a.kind == "approve_ready":
        ok, failed = 0, 0
        for iid in p["inbox_ids"]:
            m = db.query(InboxMessage).filter(InboxMessage.id == iid).first()
            if not m or m.status != "Needs review":
                continue
            try:
                await inbox_routes.approve(iid, inbox_routes.ApproveIn(), db)
                ok += 1
            except HTTPException:
                failed += 1
        return {"text": f"Approved {ok} request(s)" + (f"; {failed} couldn't be approved" if failed else "") + "."}
    if a.kind == "dismiss_inbox":
        inbox_routes.dismiss(p["inbox_id"], db)
        return {"text": "Dismissed."}
    if a.kind == "update_status":
        r = db.query(Referral).filter(Referral.id == p["referral_id"]).first()
        old = r.status
        r.status = ReferralStatus(p["status"])
        db.add(ReferralEvent(referral_id=r.id, event_type="STATUS_CHANGED",
                             detail=f"Status changed from {old.value} to {r.status.value} by {who} via the assistant."))
        db.commit()
        return {"text": f"{_name(r.patient)}'s {r.specialty_requested} referral is now {r.status.value}.",
                "navigate": {"referral_id": r.id, "label": "Open referral"}}
    if a.kind == "add_partner":
        out = external_intake.create_partner(external_intake.PartnerIn(name=p["name"], contact_email=p.get("contact_email"),
                                                                       trusted=p.get("trusted", True)), db)
        return {"text": f"Added {out['name']}. Copy their API key now; it won't be shown again. "
                        "Their email, fax and text addresses are on the Get referrals screen.",
                "secret": out["api_key"], "navigate": {"view": "channels", "label": "Get referrals"}}
    if a.kind == "set_partner":
        change = {k: v for k, v in p.items() if k in ("active", "trusted")}
        out = external_intake.update_partner(p["partner_id"], external_intake.PartnerPatch(**change), db)
        return {"text": f"Done. {out['name']} is now {'on' if out['active'] else 'off'} and {'trusted' if out['trusted'] else 'always reviewed'}."}
    if a.kind == "add_note":
        r = db.query(Referral).filter(Referral.id == p["referral_id"]).first()
        stamp = datetime.utcnow().strftime("%Y-%m-%d")
        r.notes = ((r.notes or "") + f"\n[{stamp}, {who}] {p['note']}").strip()
        db.add(ReferralEvent(referral_id=r.id, event_type="NOTE_ADDED", detail=f"{who} via the assistant: {p['note'][:300]}"))
        db.commit()
        return {"text": f"Note added to {_name(r.patient)}'s {r.specialty_requested} referral.",
                "navigate": {"referral_id": r.id, "label": "Open referral"}}
    if a.kind == "assign_provider":
        from models import Provider
        r = db.query(Referral).filter(Referral.id == p["referral_id"]).first()
        prov = db.query(Provider).filter(Provider.id == p["provider_id"]).first()
        old = r.status
        r.matched_provider_id, r.status = prov.id, ReferralStatus.SCHEDULED
        db.add(ReferralEvent(referral_id=r.id, event_type="PROVIDER_ASSIGNED",
                             detail=f"{prov.name} assigned by {who} via the assistant (was {old.value})."))
        db.commit()
        return {"text": f"{prov.name} assigned. {_name(r.patient)}'s {r.specialty_requested} referral is Scheduled.",
                "navigate": {"referral_id": r.id, "label": "Open referral"}}
    if a.kind == "update_inbox":
        m = db.query(InboxMessage).filter(InboxMessage.id == p["inbox_id"]).first()
        if m.status != "Needs review":
            raise HTTPException(status_code=409, detail=f"That request is already {m.status.lower()}")
        for k in ("patient_id", "specialty", "urgency"):
            if p.get(k):
                setattr(m, k, p[k])
        extra = json.loads(m.extracted or "{}")
        extra["missing"] = [x for x in extra.get("missing", [])
                            if not ("patient" in x and m.patient_id) and not ("specialty" in x and m.specialty)]
        extra.setdefault("flags", []).append(f"Corrected by {who} via the assistant")
        m.extracted = json.dumps(extra)
        db.commit()
        return {"text": "Request updated." + (" It's ready to approve." if _ready(m) else ""),
                "navigate": {"view": "inbox", "label": "Open inbox"}}
    if a.kind == "reopen_inbox":
        m = db.query(InboxMessage).filter(InboxMessage.id == p["inbox_id"]).first()
        if m.status != "Dismissed" or m.referral_id:
            raise HTTPException(status_code=409, detail="That request can't be reopened")
        m.status, m.handled_at = "Needs review", None
        db.commit()
        return {"text": "The request is back in the inbox.", "navigate": {"view": "inbox", "label": "Open inbox"}}
    if a.kind == "bulk_status":
        n = 0
        for rid in p["referral_ids"]:
            r = db.query(Referral).filter(Referral.id == rid).first()
            if not r or r.status.value == p["status"]:
                continue
            old = r.status
            r.status = ReferralStatus(p["status"])
            db.add(ReferralEvent(referral_id=r.id, event_type="STATUS_CHANGED",
                                 detail=f"Status changed from {old.value} to {r.status.value} by {who} via the assistant (bulk)."))
            n += 1
        db.commit()
        return {"text": f"Changed {n} referral{'s' if n != 1 else ''} to {p['status']}.",
                "navigate": {"view": "referrals", "label": "Open referrals"}}
    raise HTTPException(status_code=400, detail="Unknown action")


async def apply_action(db: Session, a: ChatAction, user: dict) -> dict:
    """Runs a stored action once and records the outcome. Used for both auto-applied and confirmed changes."""
    try:
        out = await _execute(db, a, user)
        a.status = "done"
    except HTTPException as e:
        db.rollback()
        a.status, out = "failed", {"text": f"Couldn't do that: {e.detail}"}
    except Exception as e:  # unexpected: report, never crash the chat
        db.rollback()
        a.status, out = "failed", {"text": f"Couldn't do that ({type(e).__name__})."}
    a.handled_at = datetime.utcnow()
    a.result = json.dumps({k: v for k, v in out.items() if k != "secret"})  # never store keys
    db.commit()
    return out


@router.post("/api/chat/actions/{action_id}/confirm")
async def confirm_action(action_id: str, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    a = db.query(ChatAction).filter(ChatAction.id == action_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="That action no longer exists")
    if a.status != "proposed":
        raise HTTPException(status_code=409, detail=f"That action was already {a.status}")
    if (datetime.utcnow() - a.created_at).total_seconds() > 3600:
        raise HTTPException(status_code=410, detail="That suggestion is over an hour old. Ask again.")
    out = await apply_action(db, a, user)
    return {"status": a.status, **out}


@router.post("/api/chat/actions/{action_id}/cancel")
def cancel_action(action_id: str, db: Session = Depends(get_db), _: dict = Depends(current_user)):
    a = db.query(ChatAction).filter(ChatAction.id == action_id).first()
    if not a or a.status != "proposed":
        raise HTTPException(status_code=409, detail="Nothing to cancel")
    a.status, a.handled_at = "cancelled", datetime.utcnow()
    db.commit()
    return {"status": "cancelled"}
