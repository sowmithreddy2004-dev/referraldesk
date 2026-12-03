import os

from fastapi.testclient import TestClient

from test_inbox import client, app
from test_external_intake import FORM
import external_intake
import opendata
import settings


def setup_function():
    external_intake._hits.clear()
    settings.clear_cache()


def make_pdf(text: str) -> bytes:
    """A minimal one-page PDF containing text, built by hand (no extra libraries)."""
    stream = f"BT /F1 12 Tf 40 700 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer << /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def find(code):
    return [m for m in client.get("/api/inbox").json() if m.get("submitter") and m["submitter"]["tracking_id"] == code][0]


def test_public_attachments_rules_viewing_and_copy_to_referral():
    r = client.post("/api/public/referrals", json={**FORM, "patient_dob": None, "specialty": None,
                                                   "reason": "Please see the attached letter for details."}).json()
    code = r["tracking_id"]
    up = client.post(f"/api/public/referrals/{code}/attachments",
                     files={"file": ("../../letter.pdf", make_pdf("Referral to cardiology for palpitations and heart murmur"), "application/pdf")})
    assert up.status_code == 200, up.text
    assert up.json()["file_name"] == "letter.pdf"  # path stripped
    m = find(code)
    assert m["attachments"][0]["read_text"] is True
    assert m["specialty"] == "Cardiology" and any("attached file" in f for f in m["flags"])  # read from the PDF
    assert m["status"] == "Needs review"  # never auto-created from an attachment
    bad = client.post(f"/api/public/referrals/{code}/attachments", files={"file": ("x.html", b"<script>", "text/html")})
    assert bad.status_code == 400
    assert client.post(f"/api/public/referrals/nope/attachments", files={"file": ("a.txt", b"hi", "text/plain")}).status_code == 404
    for i in range(4):
        client.post(f"/api/public/referrals/{code}/attachments", files={"file": (f"n{i}.txt", b"note", "text/html")})
    assert client.post(f"/api/public/referrals/{code}/attachments", files={"file": ("n6.txt", b"x", "text/plain")}).status_code == 400
    # viewing: signed-in only, safe headers, type from the extension not the uploader
    att = find(code)["attachments"]
    txt = [a for a in att if a["file_name"] == "n0.txt"][0]
    res = client.get(f"/api/inbox/{m['id']}/attachments/{txt['id']}")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/plain")
    assert res.headers["x-content-type-options"] == "nosniff" and res.headers["content-security-policy"] == "sandbox"
    assert TestClient(app).get(f"/api/inbox/{m['id']}/attachments/{txt['id']}").status_code == 401
    # approve: every file becomes a referral document that can be opened
    done = client.post(f"/api/inbox/{m['id']}/approve", json={"diagnosis": "R00.2 Palpitations"}).json()
    ref = client.get(f"/api/referrals/{done['referral_id']}").json()
    assert len(ref["documents"]) == 5 and "R00.2" in ref["notes"]
    assert client.get(f"/api/documents/{ref['documents'][0]['id']}").status_code == 200


def test_inbound_email_with_attachment():
    p = client.post("/api/partners", json={"name": "Mail Clinic"}).json()
    r = client.post(f"/api/inbound/email/{p['inbound_token']}",
                    data={"from": "a@clinic.example", "text": "Referral for Wen Zhao, dermatology, eczema rash"},
                    files={"attachment1": ("photo.png", b"\x89PNG fake", "image/png")}).json()
    assert r["attachments"] == 1


def test_settings_admin_only_branding_and_automation():
    s = client.get("/api/settings").json()
    assert s["auto_create"] is True
    assert client.put("/api/settings", json={"brand_color": "red"}).status_code == 422
    assert client.put("/api/settings", json={"logo_url": "http://x.example/l.png"}).status_code == 400
    new = client.put("/api/settings", json={"org_name": "Bayou Heart Partners", "brand_color": "#8a1c4a",
                                             "review_time": "two hours"}).json()
    assert new["org_name"] == "Bayou Heart Partners"
    cfg = TestClient(app).get("/api/public/intake-config").json()
    assert cfg["org_name"] == "Bayou Heart Partners" and cfg["brand_color"] == "#8a1c4a" and cfg["max_files"] == 5
    assert "auto_create" not in cfg  # automation settings stay private
    # coordinators can't change settings
    client.post("/api/auth/users", json={"name": "Coord Two", "email": "c2@example.com", "password": "coord password 2"})
    c = TestClient(app)
    c.post("/api/auth/login", json={"email": "c2@example.com", "password": "coord password 2"})
    assert c.put("/api/settings", json={"org_name": "Hijack"}).status_code == 403
    # switching automation off sends confident requests to review
    client.put("/api/settings", json={"auto_create": False})
    r = client.post("/api/inbox/ingest", json={"source": "fax", "body": "Please schedule Maria Gonzalez (DOB 1985-03-14) with endocrinology for thyroid and diabetes A1C."}).json()
    assert r["status"] == "Needs review"
    client.put("/api/settings", json={"auto_create": True, "org_name": "ReferralDesk Specialty Network", "brand_color": "#1b5fc1"})


def test_npi_search_import_and_icd10(monkeypatch):
    rec = {"number": 1234567890, "enumeration_type": "NPI-1",
           "basic": {"first_name": "JANE", "last_name": "DOE", "credential": "M.D."},
           "addresses": [{"address_purpose": "LOCATION", "address_1": "6565 FANNIN ST", "city": "HOUSTON",
                          "state": "TX", "postal_code": "770302707", "telephone_number": "713-555-0100"}],
           "taxonomies": [{"desc": "Internal Medicine, Cardiovascular Disease", "primary": True}]}
    seen = {}
    monkeypatch.setattr(opendata, "npi_search", lambda params: seen.setdefault("p", params) and {"result_count": 1, "results": [rec]})
    monkeypatch.setattr(opendata, "geocode", lambda address: (29.7113, -95.3995))
    monkeypatch.setattr(opendata, "icd_search", lambda terms: [1, ["R00.2"], None, [["R00.2", "Palpitations"]]])
    assert client.post("/api/opendata/npi-search", json={"specialty": "Cardiology"}).status_code == 400
    r = client.post("/api/opendata/npi-search", json={"specialty": "Cardiology", "postal_code": "77030"}).json()
    assert seen["p"]["taxonomy_description"] == "Cardiovascular Disease" and seen["p"]["postal_code"] == "77030*"
    assert r["results"][0]["name"] == "Dr. Jane Doe" and r["results"][0]["address"].endswith("TX, 77030")
    imp = client.post("/api/opendata/import-provider", json={"npi": "1234567890", "specialty": "Cardiology",
                                                            "network_ids": ["NET-B", "FAKE"], "availability_score": 9}).json()
    assert imp["npi"] == "1234567890" and imp["network_ids"] == ["NET-B"] and imp["located"] is True
    assert client.post("/api/opendata/import-provider", json={"npi": "1234567890", "specialty": "Cardiology"}).status_code == 409
    d = client.get("/api/provider-directory").json()
    assert any(p["npi"] == "1234567890" for p in d["providers"])
    upd = client.patch(f"/api/provider-directory/{imp['id']}", json={"availability_score": 3, "network_ids": ["NET-A"]}).json()
    assert upd["availability_score"] == 3 and upd["network_ids"] == ["NET-A"]
    assert client.get("/api/opendata/icd10?q=palpitations").json()["results"][0]["code"] == "R00.2"
    assert TestClient(app).get("/api/opendata/icd10?q=x").status_code == 401
