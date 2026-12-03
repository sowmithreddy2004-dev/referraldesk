"""
In-network provider matching engine.

Hard rules (a provider is skipped, with the reason shown):
  1. Same specialty
  2. Takes the patient's insurance network
  3. Accepting new patients
  4. Within the patient's maximum travel distance, if they gave one

Then a 0-100 score, every part of which is shown to the coordinator:
  availability  up to 30  (provider's availability score)
  wait time     up to 30  (days to the next new-patient appointment; unknown counts as average)
  distance      up to 25  (closer is better; 50 km or more scores 0)
  preferences   up to 15  (language +8, provider gender +4, telehealth +3, when the patient asked)

Deterministic and explainable on purpose: it is a ranking function, not a black box.
"""
import math

from sqlalchemy.orm import Session

from models import Patient, PatientPreference, Provider, ProviderCapacity


def _distance(lat1, lon1, lat2, lon2):
    """Old flat approximation, kept for callers that only compare distances."""
    return math.sqrt((lat1 - lat2) ** 2 + (lon1 - lon2) ** 2)


def km_between(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _evaluate(db: Session, patient: Patient, specialty: str):
    network_id = patient.insurance_plan.network_id if patient.insurance_plan else None
    pref = db.query(PatientPreference).filter(PatientPreference.patient_id == patient.id).first()
    caps = {c.provider_id: c for c in db.query(ProviderCapacity).all()}
    rows = []
    for p in db.query(Provider).filter(Provider.specialty == specialty).all():
        cap = caps.get(p.id)
        networks = [n.strip() for n in p.network_ids.split(",") if n.strip() and n.strip() != "NONE"]
        km = km_between(patient.latitude, patient.longitude, p.latitude, p.longitude)
        in_network = network_id is not None and network_id in networks
        excluded = None
        if not in_network:
            excluded = f"not in the patient's network ({network_id or 'no insurance on file'})"
        elif cap and not cap.accepts_new:
            excluded = "not accepting new patients"
        elif pref and pref.max_distance_km and km > pref.max_distance_km and not (pref.telehealth_ok and cap and cap.telehealth):
            excluded = f"{km:.0f} km away, beyond the patient's {pref.max_distance_km} km limit"

        wait = cap.wait_days if cap and cap.wait_days is not None else None
        parts = {
            "availability": round(p.availability_score / 10 * 30, 1),
            "wait": round(max(0.0, 1 - wait / 60) * 30, 1) if wait is not None else 15.0,
            "distance": round(max(0.0, 1 - km / 50) * 25, 1),
            "preferences": 0.0,
        }
        matched_prefs = []
        if pref:
            langs = [x.strip().lower() for x in (cap.languages or "").split(",")] if cap else []
            if pref.language and pref.language.lower() in langs:
                parts["preferences"] += 8
                matched_prefs.append(f"speaks {pref.language}")
            if pref.provider_gender and cap and cap.gender and cap.gender.lower() == pref.provider_gender.lower():
                parts["preferences"] += 4
                matched_prefs.append(f"{cap.gender.lower()} provider")
            if pref.telehealth_ok and cap and cap.telehealth:
                parts["preferences"] += 3
                matched_prefs.append("offers telehealth")
        score = round(sum(parts.values()), 1)
        rows.append({"provider_obj": p, "provider": p.name, "in_network": in_network, "networks": networks,
                     "eligible": excluded is None, "excluded": excluded, "availability": p.availability_score,
                     "wait_days": wait, "km": round(km, 1), "distance": round(km, 1), "parts": parts,
                     "matched_preferences": matched_prefs, "score": score if excluded is None else None,
                     "reason": "eligible" if excluded is None else f"excluded: {excluded}"})
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0)))
    return network_id, pref, rows


def find_ranked_providers(db: Session, patient: Patient, specialty: str, limit: int = 5):
    _, _, rows = _evaluate(db, patient, specialty)
    return [r["provider_obj"] for r in rows if r["eligible"]][:limit]


def explain_providers(db: Session, patient: Patient, specialty: str):
    """Transparent version of the ranking: every provider of the specialty, the score breakdown,
    and the reason any was skipped. Used by the referral drawer and the assistant."""
    network_id, pref, rows = _evaluate(db, patient, specialty)
    for r in rows:
        r.pop("provider_obj")
    return {"patient_network": network_id, "candidates": rows,
            "preferences": ({"language": pref.language, "provider_gender": pref.provider_gender,
                             "max_distance_km": pref.max_distance_km, "telehealth_ok": bool(pref.telehealth_ok)}
                            if pref else None)}
