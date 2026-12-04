from fastapi.testclient import TestClient

from test_inbox import client, app
import opendata


def test_create_patient_then_refer(monkeypatch):
    monkeypatch.setattr(opendata, "geocode", lambda a: (29.71, -95.40))
    plan = client.get("/api/insurance-plans").json()[0]["id"]
    r = client.post("/api/patients", json={"first_name": "Lena", "last_name": "Park", "date_of_birth": "1990-07-21",
                                           "insurance_plan_id": plan, "address": "6565 Fannin St, Houston, TX"})
    assert r.status_code == 200 and r.json()["located"] is True and r.json()["insurance_plan"]["id"] == plan
    pid = r.json()["id"]
    assert any(p["id"] == pid for p in client.get("/api/patients").json())
    ref = client.post("/api/referrals", json={"patient_id": pid, "specialty_requested": "Dermatology"})
    assert ref.status_code == 200
    # the same person twice is refused, with a helpful message
    dup = client.post("/api/patients", json={"first_name": "lena", "last_name": "PARK", "date_of_birth": "1990-07-21"})
    assert dup.status_code == 409 and "already a patient" in dup.json()["detail"]
    assert client.post("/api/patients", json={"first_name": "A", "last_name": "B", "date_of_birth": "2999-01-01"}).status_code == 400
    assert client.post("/api/patients", json={"first_name": "A", "last_name": "B", "date_of_birth": "1990-02-30"}).status_code == 400
    assert client.post("/api/patients", json={"first_name": "A", "last_name": "B", "date_of_birth": "1990-01-01", "insurance_plan_id": "nope"}).status_code == 400
    assert TestClient(app).post("/api/patients", json={"first_name": "A", "last_name": "B", "date_of_birth": "1990-01-01"}).status_code == 401
