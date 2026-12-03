import pytest

from test_inbox import client
import ai
import settings


def say(text):
    r = client.post("/api/chat", json={"message": text})
    assert r.status_code == 200, r.text
    return r.json()


def confirm(answer):
    acts = [a for a in answer["actions"] if a["type"] == "confirm"]
    assert acts, answer
    return client.post(f"/api/chat/actions/{acts[0]['id']}/confirm").json()


def set_auto(on):
    assert client.put("/api/settings", json={"assistant_auto_apply": on}).status_code == 200
    settings.clear_cache()


@pytest.fixture
def ask_first():
    set_auto(False)
    yield
    set_auto(True)


def test_questions():
    assert "referrals" in say("give me a summary")["reply"]
    assert "Here's what I can do" in say("help")["reply"]
    assert "Maria Gonzalez" in say("show Maria Gonzalez")["reply"]
    assert "channel" in say("where are requests coming from?")["reply"].lower()
    assert any(a.get("view") == "inbox" for a in say("open the inbox")["actions"])
    assert "Providers:" in say("list providers")["reply"]


def test_ask_first_mode_needs_confirm(ask_first):
    before = len(client.get("/api/referrals").json())
    a = say("Refer Daniel Okafor to dermatology for a rash, urgent")
    assert "Confirm" in a["reply"] and a["auto_apply"] is False
    assert len(client.get("/api/referrals").json()) == before
    done = confirm(a)
    assert done["status"] == "done" and done["navigate"]["referral_id"]
    cid = [x for x in a["actions"] if x["type"] == "confirm"][0]["id"]
    assert client.post(f"/api/chat/actions/{cid}/confirm").status_code == 409
    c = say("refer Wen Zhao to orthopedics for knee pain")
    cid = [x for x in c["actions"] if x["type"] == "confirm"][0]["id"]
    assert client.post(f"/api/chat/actions/{cid}/cancel").json()["status"] == "cancelled"


def test_auto_mode_does_it_straight_away():
    before = len(client.get("/api/referrals").json())
    a = say("refer Wen Zhao to cardiology for palpitations")
    assert a["auto_apply"] is True and "Created the Cardiology referral for Wen Zhao" in a["reply"]
    assert any(x["type"] == "done" and x["ok"] for x in a["actions"])
    assert len(client.get("/api/referrals").json()) == before + 1
    assert "Completed" in say("mark Wen Zhao's cardiology referral completed")["reply"]
    note = say("add a note to Wen Zhao's cardiology referral: patient prefers morning appointments")
    assert "Note added" in note["reply"]
    ref = [r for r in client.get("/api/referrals").json() if r["patient"]["first_name"] == "Wen" and r["specialty_requested"] == "Cardiology"][0]
    assert "prefers morning" in client.get(f"/api/referrals/{ref['id']}").json()["notes"]


def test_assign_provider_and_bulk_status():
    say("refer Maria Gonzalez to cardiology for heart murmur")
    providers = client.get("/api/provider-directory").json()["providers"]
    cardio = [p for p in providers if p["specialty"] == "Cardiology"][0]
    last = cardio["name"].split()[-1]
    out = say(f"assign Dr. {last} to Maria Gonzalez's cardiology referral")
    assert "assigned" in out["reply"], out
    bulk = say("mark all scheduled cardiology referrals as completed")
    assert "Changed" in bulk["reply"] and "Completed" in bulk["reply"], bulk


def test_inbox_correct_dismiss_reopen_and_partners():
    client.post("/api/inbox/ingest", json={"source": "fax", "body": "Please see Aisha Bello about ongoing issues."})
    assert "need review" in say("what's waiting in the inbox?")["reply"]
    fixed = say("set the request for Aisha Bello to dermatology, urgent")
    assert "updated" in fixed["reply"].lower(), fixed
    assert "Dismissed" in say("dismiss Aisha Bello")["reply"]
    assert "back in the inbox" in say("reopen Aisha's request")["reply"]
    p = say("add partner Riverside Family Medicine")
    assert [x for x in p["actions"] if x["type"] == "done"][0]["secret"].startswith("rdk_")
    assert "Riverside" in say("list partners")["reply"]
    assert "off" in say("switch off partner Riverside")["reply"]


def test_unknown_gives_help_not_a_dead_end():
    r = say("purple elephants")
    assert "not sure" in r["reply"] and "Here's what I can do" in r["reply"]
    assert "Which specialty" in say("refer Maria Gonzalez")["reply"]


def test_claude_path_chains_tools(monkeypatch):
    """With a key set, Claude decides which tools to call; the assistant runs them and returns Claude's answer."""
    calls = []

    async def fake_llm(system, messages, tools=None, max_tokens=700):
        calls.append(messages)
        if len(calls) == 1:
            assert "Right now:" in system and "apply immediately" in system and tools
            return {"content": [{"type": "tool_use", "id": "t1", "name": "create_referral",
                                 "input": {"patient_name": "Aisha Bello", "specialty": "Endocrinology", "urgency": "Urgent"}}]}
        result = messages[-1]["content"][0]["content"]
        assert '"done": true' in result
        return {"content": [{"type": "text", "text": "Done: Aisha Bello now has an urgent endocrinology referral."}]}

    monkeypatch.setattr(ai, "provider", lambda: "anthropic")
    monkeypatch.setattr(ai, "llm_call", fake_llm)
    r = say("Aisha's thyroid is acting up, get her to endocrinology quickly please")
    assert r["mode"] == "claude" and "Aisha Bello" in r["reply"]
    assert any(a["type"] == "done" and a["ok"] for a in r["actions"])


def test_claude_down_falls_back_to_rules(monkeypatch):
    async def down(*a, **k):
        raise ai.AIUnavailable("Claude returned 401: invalid x-api-key")
    monkeypatch.setattr(ai, "provider", lambda: "anthropic")
    monkeypatch.setattr(ai, "llm_call", down)
    r = say("give me a summary")
    assert r["mode"] == "rules" and "invalid x-api-key" in r["ai_error"]


def test_key_is_saved_but_never_shown():
    assert client.put("/api/settings", json={"anthropic_api_key": "not-a-key"}).status_code == 400
    s = client.put("/api/settings", json={"anthropic_api_key": "sk-ant-test-1234567890abcd", "ai_model": "claude-opus-5-5"}).json()
    assert s["anthropic_key_set"] and s["anthropic_key_hint"] == "…abcd" and "anthropic_api_key" not in s
    assert "sk-ant" not in client.get("/api/settings").text
    assert ai.api_key() == "sk-ant-test-1234567890abcd" and ai.model() == "claude-opus-5-5"
    assert client.put("/api/settings", json={"ai_model": "gpt-4"}).status_code == 400
    client.put("/api/settings", json={"anthropic_api_key": "", "ai_model": "claude-sonnet-5-5"})
    settings.clear_cache()
    assert ai.api_key() == ""


def test_voice_transcription(monkeypatch):
    import external_intake

    async def fake(data, name):
        return "what's waiting in the inbox"
    monkeypatch.setattr(external_intake, "transcribe", fake)
    r = client.post("/api/assistant/transcribe", files={"file": ("speech.webm", b"audio", "audio/webm")})
    assert r.json()["text"] == "what's waiting in the inbox"

    async def none(data, name):
        return None
    monkeypatch.setattr(external_intake, "transcribe", none)
    assert client.post("/api/assistant/transcribe", files={"file": ("s.webm", b"a", "audio/webm")}).status_code == 503
