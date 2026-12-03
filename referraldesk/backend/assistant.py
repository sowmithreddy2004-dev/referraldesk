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
              "list_partners": tool_list_partners, "intake_summary": tool_intake_summary, "navigate": tool_navigate}
CHANGE_TOOLS = {"create_referral": tool_create_referral, "approve_inbox": tool_approve_inbox,
                "approve_ready_inbox": tool_approve_ready, "dismiss_inbox": tool_dismiss_inbox,
                "update_referral_status": tool_update_referral_status, "add_partner": tool_add_partner,
                "set_partner": tool_set_partner}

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
    {"name": "create_referral", "description": "Propose creating a referral. The user must confirm.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": {"type": "string", "enum": SPECIALTIES}, "notes": _S, "urgency": {"type": "string", "enum": ["Routine", "Urgent", "Emergent"]}}, "required": ["patient_name", "specialty"]}},
    {"name": "approve_inbox", "description": "Propose approving one inbox request (by inbox_id or patient name, or 'next') to create its referral. The user must confirm.", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": _S, "specialty": {"type": "string", "enum": SPECIALTIES}}}},
    {"name": "approve_ready_inbox", "description": "Propose approving every inbox request that is ready. The user must confirm.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "dismiss_inbox", "description": "Propose dismissing an inbox request. The user must confirm.", "input_schema": {"type": "object", "properties": {"inbox_id": _S, "patient_name": _S}}},
    {"name": "update_referral_status", "description": "Propose changing a referral's status. The user must confirm.", "input_schema": {"type": "object", "properties": {"patient_name": _S, "specialty": _S, "status": {"type": "string", "enum": STATUSES}}, "required": ["patient_name", "status"]}},
    {"name": "add_partner", "description": "Propose adding an outside practice or hospital as a partner with an API key. The user must confirm.", "input_schema": {"type": "object", "properties": {"name": _S, "contact_email": _S, "trusted": {"type": "boolean"}}, "required": ["name"]}},
    {"name": "set_partner", "description": "Propose switching a partner on or off, or changing whether they are trusted. The user must confirm.", "input_schema": {"type": "object", "properties": {"name": _S, "active": {"type": "boolean"}, "trusted": {"type": "boolean"}}, "required": ["name"]}},
]

SYSTEM = (
    "You are the ReferralDesk assistant for referral coordinators at a specialty medical office. You help run the "
    "whole application: answer questions about referrals, the intake inbox, patients, providers, partners and intake "
    "channels, explain matching, open screens, and make changes. Use tools for every fact; never invent data. "
    "Change tools only PROPOSE: after calling one, tell the user in one short sentence what will happen and that "
    "they need to press Confirm. You do administrative logistics only and never give medical advice. If something "
    "is a possible emergency, say so plainly. Keep answers short; use plain sentences or a short list. "
    "Today is {today}. The person you are helping is {user}."
)


# ================================================================== running a turn

class ChatIn(BaseModel):
    message: str
    history: list[dict] = []


def _run(db, user, name, args, actions):
    args = dict(args or {})
    if name in CHANGE_TOOLS:
        res = CHANGE_TOOLS[name](db, user=user, **args)
        if res.get("proposed"):
            actions.append({"type": "confirm", "id": res["action_id"], "summary": res["summary"]})
        return res
    fn = READ_TOOLS.get(name)
    res = fn(db, **args) if fn else {"error": "unknown tool"}
    if res.get("navigate"):
        actions.append({"type": "navigate", **res["navigate"]})
    for r in (res.get("referrals") or [])[:5]:
        if isinstance(r, dict) and r.get("id"):
            actions.append({"type": "navigate", "referral_id": r["id"], "label": f"{r['patient']}, {r['specialty']}"})
    return res


async def chat(db: Session, user: dict, message: str, history: list[dict]) -> dict:
    actions: list[dict] = []
    if ai.provider() != "rules":
        msgs = [{"role": h["role"], "content": h["content"]} for h in history[-10:]
                if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str) and h["content"]]
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        msgs.append({"role": "user", "content": message[:3000]})
        system = SYSTEM.format(today=datetime.utcnow().strftime("%A %d %B %Y"), user=user.get("name", "a coordinator"))
        try:
            for _ in range(6):
                resp = await ai.llm_call(system, msgs, tools=TOOL_SCHEMAS, max_tokens=800)
                uses = [b for b in resp.get("content", []) if b.get("type") == "tool_use"]
                if not uses:
                    return {"reply": ai._text_of(resp).strip() or "Done.", "actions": _dedupe(actions), "mode": "claude"}
                msgs.append({"role": "assistant", "content": resp["content"]})
                msgs.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": u["id"],
                     "content": json.dumps(_run(db, user, u["name"], u.get("input")), default=str)} for u in uses]})
            return {"reply": "I couldn't finish that. Try asking in a simpler way.", "actions": _dedupe(actions), "mode": "claude"}
        except ai.AIUnavailable:
            actions.clear()
    return rules_chat(db, user, message, actions)


def _dedupe(actions):
    seen, out = set(), []
    for a in actions:
        k = (a["type"], a.get("id"), a.get("referral_id"), a.get("view"))
        if k not in seen:
            seen.add(k)
            out.append(a)
    return out[:8]


# ================================================================== rule-based reader (no AI key)

HELP = ("Here's what I can do:\n"
        "• Answer: \"summary\", \"what's in the inbox?\", \"which referrals are overdue?\", \"due soon\", "
        "\"show Maria Gonzalez\", \"why is Aisha's orthopedics referral stuck?\", \"where are requests coming from?\", \"list partners\"\n"
        "• Do (you confirm first): \"refer Daniel Okafor to endocrinology, urgent\", \"approve Wen Zhao\", "
        "\"approve all ready\", \"dismiss the next one\", \"mark Maria's cardiology referral completed\", "
        "\"add partner Lakeview Clinic\", \"switch off partner Lakeview\"\n"
        "• Go: \"open the inbox\", \"open Maria Gonzalez\"")


def rules_chat(db, user, message, actions):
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
    def run(tool, **kw):
        return _run(db, user, tool, kw, actions)

    def reply(text):
        return {"reply": text, "actions": _dedupe(actions), "mode": "rules"}

    def proposed(res):
        return reply(res["error"] if res.get("error") else "Check this and press Confirm to go ahead:")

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
            return proposed(run("add_partner", name=name, trusted="not trusted" not in low and "untrusted" not in low))
        m = re.search(r"partner\s+(?:called|named)?\s*([\w .&'-]+)", message, re.I)
        target = m.group(1).strip(" .") if m else None
        if target:
            target = re.sub(r"\b(off|on|as|to|trusted|untrusted)\b.*$", "", target, flags=re.I).strip() or target
        if re.search(r"\b(switch|turn) off|disable|deactivate|block|stop\b", low):
            return proposed(run("set_partner", name=target, active=False))
        if re.search(r"\b(switch|turn) on|enable|activate|reactivate\b", low):
            return proposed(run("set_partner", name=target, active=True))
        if re.search(r"\buntrust|not trusted|always review\b", low):
            return proposed(run("set_partner", name=target, trusted=False))
        if re.search(r"\btrust", low) and target:
            return proposed(run("set_partner", name=target, trusted=True))
        res = run("list_partners")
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
            res = run("navigate", patient_name=pname, specialty=spec)
            return reply(res.get("error") or f"Opening {res['navigate']['label']}.")
        for k in VIEWS:
            if target.startswith(k):
                res = run("navigate", view=k)
                return reply(f"Opening {res['navigate']['label']}.")

    # ---- inbox actions
    if re.search(r"\bapprove (all|every|everything|the ready|all the ready|ready)\b", low):
        return proposed(run("approve_ready_inbox"))
    if re.search(r"\b(approve|accept)\b", low):
        return proposed(run("approve_inbox", patient_name=pname or ("next" if re.search(r"\b(next|first|top)\b", low) else None), specialty=spec))
    if re.search(r"\b(dismiss|reject|decline)\b", low):
        return proposed(run("dismiss_inbox", patient_name=pname or "next"))

    # ---- status change
    if status and patient and re.search(r"\b(mark|set|move|change|update|make)\b", low):
        return proposed(run("update_referral_status", patient_name=pname, specialty=spec, status=status))

    # ---- create a referral
    if re.search(r"\b(refer|book|create|need(?:s)? to see|see an?|send)\b", low) and (patient or spec) \
            and not re.search(r"\b(why|which|how many|list|show)\b", low):
        if not patient:
            return reply("Which patient is this referral for?")
        if not spec:
            return reply(f"Which specialty for {pname}? ({', '.join(SPECIALTIES)})")
        return proposed(run("create_referral", patient_name=pname, specialty=spec, notes=message,
                            urgency=ai._rule_urgency(message)))

    # ---- why stuck / matching
    if re.search(r"\b(why|stuck|explain|no match|match)\b", low) and patient and spec:
        r = run("explain_matching", patient_name=pname, specialty=spec)
        if r.get("error"):
            return reply(r["error"])
        ok = [c for c in r["candidates"] if c["in_network"]]
        if ok:
            return reply(f"{pname} ({r['patient_network']}) has {len(ok)} in-network {spec} provider(s); the best is {ok[0]['provider']}.")
        return reply(f"{pname}'s plan is in network {r.get('patient_network')}, and no {spec} provider accepts it, so the referral stays in Matching. "
                     "Options: add an in-network provider, or ask the patient about out-of-network care.")

    # ---- inbox questions
    if re.search(r"\b(inbox|waiting|to review|needs? review|pending|incoming)\b", low):
        res = run("list_inbox")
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
        res = run("intake_summary")
        parts = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(res["requests_by_channel"].items(), key=lambda kv: -kv[1])) or "none yet"
        outcome = ", ".join(f"{k.lower()}: {v}" for k, v in res["requests_by_outcome"].items())
        return reply(f"Requests by channel: {parts}. Outcomes: {outcome or 'none yet'}.")

    # ---- lists by due time / status
    if re.search(r"\b(due soon|due today|due within|about to be late|at risk)\b", low):
        res = run("search_referrals", due_soon=True, specialty=spec)
        if not res["count"]:
            return reply("Nothing is due within the next day.")
        return reply(f"{res['count']} due within a day:\n" + "\n".join(f"• {r['patient']}, {r['specialty']}: {r['due']}" for r in res["referrals"][:8]))
    if status and not patient:
        res = run("search_referrals", status=status, specialty=spec)
        if not res["count"]:
            return reply(f"No {spec + ' ' if spec else ''}referrals are {status.lower()}.")
        names = ", ".join(f"{x['patient']} ({x['specialty']})" for x in res["referrals"][:6])
        return reply(f"{res['count']} referral(s) are {status}: {names}{'…' if res['count'] > 6 else ''}.")

    # ---- a patient
    if patient:
        res = run("referral_details", patient_name=pname, specialty=spec)
        if not res["referrals"]:
            return reply(f"{pname} (born {res['date_of_birth']}, {res['insurance'] or 'no insurance on file'}) has no referrals yet. "
                         f"Say \"refer {patient.first_name} to …\" to create one.")
        lines = [f"• {r['specialty']}: {r['status']}" + (f", {r['provider']}" if r["provider"] else "") + (f", {r['due']}" if r["due"] else "")
                 for r in res["referrals"]]
        return reply(f"{pname} ({res['insurance'] or 'no insurance on file'}):\n" + "\n".join(lines))

    # ---- overview
    if re.search(r"\b(how many|stats|summary|overview|status|board|today|how are we|dashboard)\b", low):
        s = run("get_stats")
        parts = ", ".join(f"{k.lower()}: {v}" for k, v in s["by_status"].items()) or "no referrals yet"
        text = f"{s['total_referrals']} referrals ({parts}). {s['late']} late. {s['inbox_needs_review']} inbox request(s) need review"
        text += f", {s['inbox_emergent']} flagged as possible emergencies." if s["inbox_emergent"] else "."
        return reply(text)

    return reply("I didn't catch that. " + HELP)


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
    raise HTTPException(status_code=400, detail="Unknown action")


@router.post("/api/chat/actions/{action_id}/confirm")
async def confirm_action(action_id: str, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    a = db.query(ChatAction).filter(ChatAction.id == action_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="That action no longer exists")
    if a.status != "proposed":
        raise HTTPException(status_code=409, detail=f"That action was already {a.status}")
    if (datetime.utcnow() - a.created_at).total_seconds() > 3600:
        raise HTTPException(status_code=410, detail="That suggestion is over an hour old. Ask again.")
    try:
        out = await _execute(db, a, user)
        a.status = "done"
    except HTTPException as e:
        db.rollback()
        a.status, out = "failed", {"text": f"Couldn't do that: {e.detail}"}
    a.handled_at = datetime.utcnow()
    a.result = json.dumps({k: v for k, v in out.items() if k != "secret"})  # never store keys
    db.commit()
    return {"status": a.status, **out}


@router.post("/api/chat/actions/{action_id}/cancel")
def cancel_action(action_id: str, db: Session = Depends(get_db), _: dict = Depends(current_user)):
    a = db.query(ChatAction).filter(ChatAction.id == action_id).first()
    if not a or a.status != "proposed":
        raise HTTPException(status_code=409, detail="Nothing to cancel")
    a.status, a.handled_at = "cancelled", datetime.utcnow()
    db.commit()
    return {"status": "cancelled"}
