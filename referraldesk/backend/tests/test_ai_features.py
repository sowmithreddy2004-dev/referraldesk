from fastapi.testclient import TestClient

from test_inbox import client, app
from test_external_intake import FORM
import ai
import external_intake
import insights
import settings


def setup_function():
    external_intake._hits.clear()
    settings.clear_cache()


def teardown_function():
    """Close what these tests opened, so later tests don't see them as duplicates."""
    for r in client.get("/api/referrals").json():
        if r["status"] != "Completed":
            client.patch(f"/api/referrals/{r['id']}/status", json={"status": "Completed"})
    for m in client.get("/api/inbox").json():
        if m["status"] == "Needs review":
            client.post(f"/api/inbox/{m['id']}/dismiss")


def pid(first):
    return [p for p in client.get("/api/patients").json() if p["first_name"] == first][0]["id"]


def providers(spec):
    return [p for p in client.get("/api/provider-directory").json()["providers"] if p["specialty"] == spec]


# ---------------------------------------------------------------- smarter matching

def test_matching_weighs_wait_preferences_and_limits():
    ref = client.post("/api/referrals", json={"patient_id": pid("Maria"), "specialty_requested": "Cardiology"}).json()
    base = client.get(f"/api/referrals/{ref['id']}/match-explanation").json()
    eligible = [c for c in base["candidates"] if c["eligible"]]
    assert eligible and set(eligible[0]["parts"]) == {"availability", "wait", "distance", "preferences"}
    top, second = eligible[0]["provider"], (eligible[1]["provider"] if len(eligible) > 1 else None)
    cards = {p["name"]: p for p in providers("Cardiology")}
    # the current favourite stops taking new patients: it is skipped, with the reason
    client.patch(f"/api/provider-directory/{cards[top]['id']}", json={"accepts_new": False})
    ex = client.get(f"/api/referrals/{ref['id']}/match-explanation").json()
    row = [c for c in ex["candidates"] if c["provider"] == top][0]
    assert not row["eligible"] and "new patients" in row["excluded"]
    client.patch(f"/api/provider-directory/{cards[top]['id']}", json={"accepts_new": True})
    if second:
        # a long wait for the favourite plus a language match for the other flips the order
        client.patch(f"/api/provider-directory/{cards[top]['id']}", json={"wait_days": 90})
        client.patch(f"/api/provider-directory/{cards[second]['id']}", json={"wait_days": 3, "languages": "English,Spanish"})
        client.put(f"/api/patients/{pid('Maria')}/preferences", json={"language": "Spanish", "telehealth_ok": False})
        ex = client.get(f"/api/referrals/{ref['id']}/match-explanation").json()
        first = [c for c in ex["candidates"] if c["eligible"]][0]
        assert first["provider"] == second and "speaks Spanish" in first["matched_preferences"]
        assert ex["preferences"]["language"] == "Spanish"
    # a 1 km travel limit leaves nobody eligible
    client.put(f"/api/patients/{pid('Maria')}/preferences", json={"max_distance_km": 1})
    ex = client.get(f"/api/referrals/{ref['id']}/match-explanation").json()
    assert all(not c["eligible"] for c in ex["candidates"] if c["km"] > 1)
    client.put(f"/api/patients/{pid('Maria')}/preferences", json={})
    assert client.post(f"/api/referrals/{ref['id']}/rematch").json()["ok"]


# ---------------------------------------------------------------- at risk and summary

def test_at_risk_and_daily_summary():
    ref = client.post("/api/referrals", json={"patient_id": pid("Aisha"), "specialty_requested": "Orthopedics"}).json()
    risky = client.get("/api/insights/at-risk").json()["referrals"]
    mine = [r for r in risky if r["referral_id"] == ref["id"]][0]
    assert mine["level"] == "high" and "won't match" in mine["reasons"][0]
    s = client.get("/api/reports/summary?days=1").json()
    assert s["referrals"]["created"] >= 1 and s["written_by"] == "template"
    assert "requests arrived today" in s["written"] and s["at_risk_total"] >= 1
    assert TestClient(app).get("/api/reports/summary").status_code == 401


# ---------------------------------------------------------------- drafted messages

def test_drafts_and_sending(monkeypatch):
    sent = client.post("/api/public/referrals", json={**FORM, "patient_dob": None, "specialty": None,
                                                      "reason": "Please see this patient."}).json()
    m = [x for x in client.get("/api/inbox").json() if x.get("submitter") and x["submitter"]["tracking_id"] == sent["tracking_id"]][0]
    d = client.post(f"/api/inbox/{m['id']}/draft-message", json={"kind": "missing_info"}).json()
    assert d["to_email"] == "lee@hillside.example" and "which specialty" in d["body"] and d["written_by"] == "template"
    assert d["can_send"] is False
    done = client.post(f"/api/inbox/{m['id']}/approve", json={"specialty": "Orthopedics"}).json()
    u = client.post(f"/api/referrals/{done['referral_id']}/draft-message", json={"kind": "status_update", "audience": "referrer"}).json()
    assert u["to_email"] == "lee@hillside.example" and "James Whitfield" in u["body"]
    pt = client.post(f"/api/referrals/{done['referral_id']}/draft-message", json={"kind": "status_update", "audience": "patient"}).json()
    assert pt["body"].startswith("Hello James")
    assert client.post("/api/messages/send", json={"to_email": "a@b.co", "subject": "x", "body": "y"}).status_code == 400
    outbox = []
    monkeypatch.setattr(insights, "email_enabled", lambda: True)
    monkeypatch.setattr(insights, "send_email", lambda to, subj, body: outbox.append((to, subj)))
    ok = client.post("/api/messages/send", json={"to_email": u["to_email"], "subject": u["subject"], "body": u["body"],
                                                 "referral_id": done["referral_id"]})
    assert ok.status_code == 200 and outbox[0][0] == "lee@hillside.example"
    ev = client.get(f"/api/referrals/{done['referral_id']}").json()["events"]
    assert any(e["event_type"] == "MESSAGE_SENT" for e in ev)


def test_claude_writes_drafts_when_connected(monkeypatch):
    async def fake(system, messages, **k):
        return {"content": [{"type": "text", "text": '{"subject": "Your referral", "body": "Hello from Claude"}'}]}
    monkeypatch.setattr(ai, "provider", lambda: "anthropic")
    monkeypatch.setattr(ai, "llm_call", fake)
    ref = client.post("/api/referrals", json={"patient_id": pid("Wen"), "specialty_requested": "Dermatology"}).json()
    d = client.post(f"/api/referrals/{ref['id']}/draft-message", json={"kind": "status_update", "audience": "patient"}).json()
    assert d["written_by"] == "claude" and d["body"] == "Hello from Claude"


# ---------------------------------------------------------------- reading scans and voicemail

def test_scanned_image_is_read_by_claude(monkeypatch):
    async def fake_read(data, ext):
        assert ext == ".png"
        return "Referral letter. Patient: Daniel Okafor. Please see dermatology for psoriasis and rash."
    monkeypatch.setattr(ai, "read_file", fake_read)
    r = client.post("/api/public/referrals", json={**FORM, "patient_first_name": "D", "patient_last_name": "O", "patient_dob": None,
                                                   "specialty": None, "reason": "See the faxed letter attached."}).json()
    up = client.post(f"/api/public/referrals/{r['tracking_id']}/attachments", files={"file": ("fax.png", b"\x89PNG scan", "image/png")}).json()
    assert up["read_by"] == "claude"
    m = [x for x in client.get("/api/inbox").json() if x.get("submitter") and x["submitter"]["tracking_id"] == r["tracking_id"]][0]
    assert m["patient_name"] == "Daniel Okafor" and m["specialty"] == "Dermatology" and m["status"] == "Needs review"
    assert "psoriasis" in m["attachments"][0]["text"]


def test_voicemail_is_transcribed(monkeypatch):
    async def fake_tx(data, name):
        return "Hi, this is Wen Zhao, my doctor said I need to see an endocrinologist about my thyroid and A1C."
    monkeypatch.setattr(external_intake, "transcribe", fake_tx)
    r = client.post("/api/inbox/voicemail", files={"file": ("vm.mp3", b"ID3 fake audio", "audio/mpeg")}).json()
    assert r["source"] == "phone" and r["patient_name"] == "Wen Zhao" and r["specialty"] == "Endocrinology"
    assert r["attachments"][0]["file_name"] == "vm.mp3" and "thyroid" in r["attachments"][0]["text"]
    assert client.post("/api/inbox/voicemail", files={"file": ("vm.exe", b"x", "audio/mpeg")}).status_code == 400
    p = client.post("/api/partners", json={"name": "Phone Clinic"}).json()
    ok = client.post(f"/api/inbound/voicemail/{p['inbound_token']}", data={"From": "+15551230000"},
                     files={"audio": ("rec.wav", b"RIFF audio", "audio/wav")}).json()
    assert ok["transcribed"] is True
    bad = client.post(f"/api/inbound/voicemail/{p['inbound_token']}", data={"RecordingUrl": "https://evil.example/x"})
    assert bad.status_code == 400


def test_voicemail_without_transcriber_still_arrives(monkeypatch):
    monkeypatch.setattr(external_intake, "TRANSCRIBE_URL", "")
    r = client.post("/api/inbox/voicemail", files={"file": ("vm.mp3", b"ID3 fake", "audio/mpeg")}).json()
    assert r["status"] == "Needs review" and "listen to the attached recording" in r["body"]


# ---------------------------------------------------------------- the assistant knows all of it

def say(t):
    return client.post("/api/chat", json={"message": t}).json()


def test_assistant_uses_new_abilities():
    assert "at risk" in say("which referrals are at risk?")["reply"] or "Nothing looks at risk" in say("which referrals are at risk?")["reply"]
    assert "requests arrived" in say("give me the daily summary")["reply"]
    pref = say("Daniel Okafor prefers a female doctor who speaks Spanish, within 20 km")
    assert "Preferences saved" in pref["reply"], pref
    name = providers("Cardiology")[0]["name"].split()[-1]
    cap = say(f"Dr. {name}'s wait is 45 days")
    assert "Updated" in cap["reply"], cap
    assert [p for p in providers("Cardiology") if p["name"].endswith(name)][0]["wait_days"] == 45
    client.post("/api/referrals", json={"patient_id": pid("James"), "specialty_requested": "Cardiology"})
    assert "Finding a provider again" in say("find another provider for James Whitfield's cardiology referral")["reply"]
    d = say("draft a status update to the referrer for James Whitfield's cardiology referral")
    assert any(a["type"] == "navigate" and a.get("referral_id") for a in d["actions"])
