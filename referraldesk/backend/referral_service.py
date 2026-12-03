"""Shared referral-creation logic, used by the REST route, the inbox and the chatbot.

Keeping this in one place means every channel produces the same audit trail
(CREATED, QUEUED_FOR_MATCHING) and goes through the same async matching worker.
"""
from sqlalchemy.orm import Session

from models import Patient, Referral, ReferralEvent, ReferralStatus
from queue_worker import enqueue_job


async def create_referral_record(
    db: Session, patient: Patient, specialty: str, notes: str | None = None, origin: str | None = None
) -> Referral:
    referral = Referral(
        patient_id=patient.id,
        specialty_requested=specialty,
        status=ReferralStatus.NEW,
        notes=notes,
    )
    db.add(referral)
    db.commit()
    db.refresh(referral)

    via = f" via {origin}" if origin else ""
    db.add(ReferralEvent(
        referral_id=referral.id,
        event_type="CREATED",
        detail=f"Referral created for {patient.first_name} {patient.last_name} "
               f"requesting {specialty}{via}.",
    ))
    referral.status = ReferralStatus.MATCHING
    db.add(ReferralEvent(
        referral_id=referral.id,
        event_type="QUEUED_FOR_MATCHING",
        detail="Enqueued to background matching worker (local SQS/Lambda stand-in).",
    ))
    db.commit()
    db.refresh(referral)

    await enqueue_job({"type": "MATCH_REFERRAL", "referral_id": referral.id})
    return referral
