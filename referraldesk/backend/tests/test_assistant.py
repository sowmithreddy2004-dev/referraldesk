from test_inbox import client


def say(text):
    r = client.post("/api/chat", json={"message": text})
    assert r.status_code == 200, r.text
    return r.json()


def confirm(answer):
    acts = [a for a in answer["actions"] if a["type"] == "confirm"]
    assert acts, answer
    return client.post(f"/api/chat/actions/{acts[0]['id']}/confirm").json()


def test_questions():
    assert "referrals" in say("give me a summary")["reply"]
    assert "Here's what I can do" in say("help")["reply"]
    assert "Maria Gonzalez" in say("show Maria Gonzalez")["reply"]
    assert "channel" in say("where are requests coming from?")["reply"].lower()
    nav = say("open the inbox")
    assert any(a.get("view") == "inbox" for a in nav["actions"])


def test_create_referral_needs_confirm():
    before = len(client.get("/api/referrals").json())
    a = say("Refer Daniel Okafor to dermatology for a rash, urgent")
    assert "Confirm" in a["reply"] and "Daniel Okafor" in [x for x in a["actions"] if x["type"] == "confirm"][0]["summary"]
    assert len(client.get("/api/referrals").json()) == before  # nothing yet
    done = confirm(a)
    assert done["status"] == "done" and done["navigate"]["referral_id"]
    assert len(client.get("/api/referrals").json()) == before + 1
    again = client.post(f"/api/chat/actions/{[x for x in a['actions'] if x['type']=='confirm'][0]['id']}/confirm")
    assert again.status_code == 409


def test_status_change_and_cancel():
    a = say("mark Wen Zhao's cardiology referral completed")
    if "no Cardiology referral" in a["reply"] or "has no" in a["reply"]:
        confirm(say("refer Wen Zhao to cardiology for palpitations"))
        a = say("mark Wen Zhao's cardiology referral completed")
    cid = [x for x in a["actions"] if x["type"] == "confirm"][0]["id"]
    assert client.post(f"/api/chat/actions/{cid}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/chat/actions/{cid}/confirm").status_code == 409
    done = confirm(say("mark Wen Zhao's cardiology referral completed"))
    assert "Completed" in done["text"]


def test_inbox_actions_and_partners():
    client.post("/api/inbox/ingest", json={"source": "fax", "body": "Please see Aisha Bello about ongoing issues."})
    assert "need review" in say("what's waiting in the inbox?")["reply"]
    d = say("dismiss Aisha Bello")
    assert confirm(d)["status"] == "done"
    p = say("add partner Riverside Family Medicine")
    out = confirm(p)
    assert out["secret"].startswith("rdk_")
    assert "Riverside" in say("list partners")["reply"]
    off = confirm(say("switch off partner Riverside"))
    assert "off" in off["text"]


def test_ambiguous_and_unknown():
    assert "didn't catch" in say("purple elephants")["reply"]
    assert "Which specialty" in say("refer Maria Gonzalez")["reply"]
