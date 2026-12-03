from test_inbox import client  # shares the seeded test database and app

import external_intake

FORM = {
    "submitter_type": "clinic", "submitter_name": "Dr. Lee", "submitter_org": "Hillside Family Practice",
    "submitter_email": "lee@hillside.example", "patient_first_name": "James", "patient_last_name": "Whitfield",
    "patient_dob": "1972-11-02", "specialty": "Orthopedics", "urgency": "Routine",
    "reason": "Right knee pain after a fall, swelling for two weeks, X-ray attached at visit.", "consent": True,
}


def setup_function():
    external_intake._hits.clear()


def test_intake_config_lists_specialties():
    c = client.get("/api/public/intake-config").json()
    assert "Cardiology" in c["specialties"] and c["emergency_notice"]


def test_public_form_auto_creates_only_for_a_verified_patient():
    ok = client.post("/api/public/referrals", json=FORM).json()
    assert ok["status"] == "Accepted"
    assert client.get(f"/api/public/track/{ok['tracking_id']}").json()["status"] in ("Accepted", "Scheduled")
    wrong_dob = client.post("/api/public/referrals", json={**FORM, "specialty": "Dermatology", "patient_dob": "1972-11-03",
                                                           "reason": "Itchy eczema rash on both hands for a month."}).json()
    assert wrong_dob["status"] == "Received"


def test_unverified_public_form_goes_to_review_and_can_be_tracked():
    r = client.post("/api/public/referrals", json={**FORM, "patient_dob": None, "specialty": "Endocrinology",
                                                   "reason": "Thyroid levels high, please see endocrinology."})
    assert r.status_code == 200, r.text
    code = r.json()["tracking_id"]
    m = [m for m in client.get("/api/inbox").json() if m.get("submitter") and m["submitter"]["tracking_id"] == code][0]
    assert m["status"] == "Needs review" and not m["referral_id"]
    assert m["submitter"]["org"] == "Hillside Family Practice" and m["submitter"]["tracking_id"] == code
    assert any("public form" in f for f in m["flags"]) and m["submitter"]["patient"]["last_name"] == "Whitfield"
    t = client.get(f"/api/public/track/{code}").json()
    assert t["status"] == "In review" and "Whitfield" not in str(t)
    client.post(f"/api/inbox/{m['id']}/approve", json={})
    assert client.get(f"/api/public/track/{code}").json()["status"] in ("Accepted", "Scheduled")


def test_public_form_validation_honeypot_and_rate_limit():
    assert client.post("/api/public/referrals", json={**FORM, "consent": False}).status_code == 400
    assert client.post("/api/public/referrals", json={**FORM, "submitter_email": None}).status_code == 400
    assert client.post("/api/public/referrals", json={**FORM, "specialty": "Astrology"}).status_code == 400
    before = len(client.get("/api/inbox").json())
    hp = client.post("/api/public/referrals", json={**FORM, "website": "http://spam"})
    assert hp.status_code == 200 and len(client.get("/api/inbox").json()) == before
    external_intake._hits.clear()
    codes = [client.post("/api/public/referrals", json=FORM).status_code for _ in range(external_intake.PUBLIC_RATE_LIMIT + 1)]
    assert codes[-1] == 429 and codes[0] == 200
    assert client.get("/api/public/track/not-a-real-code").status_code == 404


def test_partner_api_key_json_and_fhir():
    p = client.post("/api/partners", json={"name": "Northside Hospital", "contact_email": "ref@northside.example"}).json()
    key = p["api_key"]
    assert key.startswith("rdk_") and "api_key" not in client.get("/api/partners").json()[0]
    assert client.post("/api/partner/referrals", json={"specialty": "Cardiology"}).status_code == 401
    assert client.post("/api/partner/referrals", json={"specialty": "Cardiology"},
                       headers={"X-API-Key": "rdk_wrong"}).status_code == 401
    r = client.post("/api/partner/referrals", headers={"X-API-Key": key}, json={
        "patient_first_name": "Wen", "patient_last_name": "Zhao", "specialty": "Endocrinology",
        "reason": "Thyroid nodule and rising A1C, diabetes management", "external_id": "NS-42"}).json()
    assert r["external_id"] == "NS-42" and r["inbox_status"] == "Auto-created" and r["referral_id"]
    fhir = {"resourceType": "ServiceRequest", "id": "sr-9", "priority": "routine",
            "subject": {"display": "Aisha Bello"}, "code": {"text": "Dermatology consult"},
            "note": [{"text": "eczema rash on both arms"}]}
    f = client.post("/api/partner/referrals", headers={"X-API-Key": key}, json=fhir).json()
    assert f["external_id"] == "sr-9" and f["triage"]["specialty"] == "Dermatology"
    # untrusted partner: confident requests still wait for review
    client.patch(f"/api/partners/{p['id']}", json={"trusted": False})
    u = client.post("/api/partner/referrals", headers={"X-API-Key": key}, json={
        "patient_first_name": "Daniel", "patient_last_name": "Okafor", "specialty": "Cardiology",
        "reason": "palpitations and heart murmur"}).json()
    assert u["inbox_status"] == "Needs review"
    # rotate: old key stops working
    new = client.post(f"/api/partners/{p['id']}/rotate-key").json()["api_key"]
    assert client.post("/api/partner/referrals", headers={"X-API-Key": key}, json={"specialty": "Cardiology"}).status_code == 401
    client.patch(f"/api/partners/{p['id']}", json={"active": False})
    assert client.post("/api/partner/referrals", headers={"X-API-Key": new}, json={"specialty": "Cardiology"}).status_code == 401


def test_inbound_email_fax_sms_webhooks():
    p = client.post("/api/partners", json={"name": "Lakeview Clinic"}).json()
    tok = p["inbound_token"]
    # SendGrid/Mailgun style form post
    e = client.post(f"/api/inbound/email/{tok}", data={"from": "frontdesk@lakeview.example",
                    "subject": "Referral", "text": "Please refer Maria Gonzalez to dermatology for a changing mole."})
    assert e.status_code == 200 and e.json()["tracking_id"]
    # Twilio SMS style
    s = client.post(f"/api/inbound/sms/{tok}", data={"From": "+15551234567", "Body": "Daniel Okafor needs orthopedics for knee pain"})
    assert s.status_code == 200
    # JSON fax-to-text
    fx = client.post(f"/api/inbound/fax/{tok}", json={"from": "Fax 555-0100", "text": "Referral for Wen Zhao, cardiology, palpitations"})
    assert fx.status_code == 200
    assert client.post("/api/inbound/email/bad-token", data={"text": "x"}).status_code == 404
    assert client.post(f"/api/inbound/pager/{tok}", data={"text": "x"}).status_code == 404
    assert client.post(f"/api/inbound/email/{tok}", data={"subject": "empty"}).status_code == 400
    summary = client.get("/api/intake/summary").json()
    assert summary["by_channel"].get("email") and summary["by_channel"].get("sms") and summary["by_channel"].get("fax")


def test_new_patient_from_public_form():
    r = client.post("/api/public/referrals", json={**FORM, "patient_first_name": "Priya", "patient_last_name": "Nair",
                                                   "patient_dob": "1994-05-06", "specialty": "Dermatology",
                                                   "reason": "Changing mole on the back, family history of melanoma."}).json()
    assert r["status"] == "Received"
    m = [m for m in client.get("/api/inbox").json() if m.get("submitter") and m["submitter"]["tracking_id"] == r["tracking_id"]][0]
    assert m["patient_id"] is None
    plans = client.get("/api/insurance-plans").json()
    out = client.post(f"/api/inbox/{m['id']}/create-patient", json={"insurance_plan_id": plans[0]["id"]}).json()
    assert out["patient_name"] == "Priya Nair" and out["patient_id"]
    assert client.post(f"/api/inbox/{m['id']}/create-patient", json={}).status_code == 409
    done = client.post(f"/api/inbox/{m['id']}/approve", json={}).json()
    assert done["status"] == "Approved" and done["referral_id"]
