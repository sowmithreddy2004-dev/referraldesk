import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Integer, Float, DateTime, ForeignKey, Enum, Text, Boolean
)
from sqlalchemy.orm import relationship

from database import Base


def gen_id():
    return str(uuid.uuid4())


class ReferralStatus(str, enum.Enum):
    NEW = "New"
    MATCHING = "Matching"
    SCHEDULED = "Scheduled"
    COMPLETED = "Completed"
    OVERDUE = "Overdue"


class InsurancePlan(Base):
    __tablename__ = "insurance_plans"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    network_id = Column(String, nullable=False)  # used to match provider networks

    patients = relationship("Patient", back_populates="insurance_plan")


class Patient(Base):
    __tablename__ = "patients"

    id = Column(String, primary_key=True, default=gen_id)
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)
    date_of_birth = Column(String, nullable=False)
    ehr_patient_id = Column(String, nullable=True)  # id in the Mock EHR system
    insurance_plan_id = Column(String, ForeignKey("insurance_plans.id"))
    latitude = Column(Float, default=29.7604)   # default: Houston, TX
    longitude = Column(Float, default=-95.3698)

    insurance_plan = relationship("InsurancePlan", back_populates="patients")
    referrals = relationship("Referral", back_populates="patient")


class Provider(Base):
    __tablename__ = "providers"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    specialty = Column(String, nullable=False, index=True)
    network_ids = Column(String, nullable=False)  # comma-separated list of network ids
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    availability_score = Column(Integer, default=5)  # 0-10, higher = more openings

    referrals = relationship("Referral", back_populates="matched_provider")


class Referral(Base):
    __tablename__ = "referrals"

    id = Column(String, primary_key=True, default=gen_id)
    patient_id = Column(String, ForeignKey("patients.id"), nullable=False)
    specialty_requested = Column(String, nullable=False)
    status = Column(Enum(ReferralStatus), default=ReferralStatus.NEW, nullable=False)
    matched_provider_id = Column(String, ForeignKey("providers.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    sla_due_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)

    patient = relationship("Patient", back_populates="referrals")
    matched_provider = relationship("Provider", back_populates="referrals")
    events = relationship(
        "ReferralEvent", back_populates="referral",
        order_by="ReferralEvent.created_at", cascade="all, delete-orphan"
    )
    documents = relationship(
        "ReferralDocument", back_populates="referral", cascade="all, delete-orphan"
    )


class ReferralEvent(Base):
    """Append-only audit log. Rows are never updated or deleted."""
    __tablename__ = "referral_events"

    id = Column(String, primary_key=True, default=gen_id)
    referral_id = Column(String, ForeignKey("referrals.id"), nullable=False)
    event_type = Column(String, nullable=False)   # e.g. CREATED, MATCHED, STATUS_CHANGED
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    referral = relationship("Referral", back_populates="events")


class ReferralDocument(Base):
    __tablename__ = "referral_documents"

    id = Column(String, primary_key=True, default=gen_id)
    referral_id = Column(String, ForeignKey("referrals.id"), nullable=False)
    file_name = Column(String, nullable=False)
    storage_path = Column(String, nullable=False)  # local path now, S3 key later
    content_type = Column(String, nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow)

    referral = relationship("Referral", back_populates="documents")


class InboxMessage(Base):
    """An inbound referral request from any channel (fax, email, portal, EHR/FHIR, voicemail, chat).

    The raw text is kept as received; `extracted` holds the structured fields the
    triage step pulled out of it, so a coordinator can always see what the system understood.
    """
    __tablename__ = "inbox_messages"

    id = Column(String, primary_key=True, default=gen_id)
    source = Column(String, nullable=False, index=True)      # fax | email | portal | phone | ehr_fhir | csv | chat
    sender = Column(String, nullable=True)
    subject = Column(String, nullable=True)
    body = Column(Text, nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow, index=True)
    status = Column(String, nullable=False, default="New", index=True)  # Auto-created | Needs review | Approved | Dismissed
    urgency = Column(String, nullable=True)                  # Routine | Urgent | Emergent
    specialty = Column(String, nullable=True)
    patient_id = Column(String, ForeignKey("patients.id"), nullable=True)
    confidence = Column(Float, nullable=True)
    extracted = Column(Text, nullable=True)                  # JSON: summary, missing, flags, reasoning
    ai_mode = Column(String, nullable=True)                  # claude | rules
    referral_id = Column(String, ForeignKey("referrals.id"), nullable=True)
    handled_at = Column(DateTime, nullable=True)

    patient = relationship("Patient")
    submission = relationship("ExternalSubmission", uselist=False, viewonly=True,
                              primaryjoin="InboxMessage.id == foreign(ExternalSubmission.inbox_message_id)")
    attachments = relationship("InboxAttachment", viewonly=True, order_by="InboxAttachment.created_at",
                               primaryjoin="InboxMessage.id == foreign(InboxAttachment.inbox_message_id)")


class ReferralPartner(Base):
    """An outside organisation allowed to send referrals in (a clinic, hospital, EHR integration).

    Each partner gets an API key (only a SHA-256 hash is stored) and a secret inbound token used in
    the email and fax webhook URLs, so every external message is traceable to who sent it.
    """
    __tablename__ = "referral_partners"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    contact_email = Column(String, nullable=True)
    api_key_hash = Column(String, nullable=False, index=True)
    key_prefix = Column(String, nullable=False)              # first characters, shown in the UI
    inbound_token = Column(String, nullable=False, index=True)
    trusted = Column(Boolean, nullable=False, default=True)   # confident requests may auto-create
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)
    submissions = Column(Integer, nullable=False, default=0)


class ExternalSubmission(Base):
    """Who sent an outside request and how to reach them. The id doubles as the tracking code
    given to the sender (a random UUID, so it cannot be guessed)."""
    __tablename__ = "external_submissions"

    id = Column(String, primary_key=True, default=gen_id)
    inbox_message_id = Column(String, ForeignKey("inbox_messages.id"), nullable=False, index=True)
    channel = Column(String, nullable=False)                  # web_form | partner_api | email | fax | sms
    partner_id = Column(String, ForeignKey("referral_partners.id"), nullable=True)
    submitter_type = Column(String, nullable=True)            # clinic | patient | partner
    submitter_name = Column(String, nullable=True)
    submitter_org = Column(String, nullable=True)
    submitter_email = Column(String, nullable=True)
    submitter_phone = Column(String, nullable=True)
    patient_first_name = Column(String, nullable=True)   # as typed by the sender, to add a new patient
    patient_last_name = Column(String, nullable=True)
    patient_dob = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    inbox_message = relationship("InboxMessage")
    partner = relationship("ReferralPartner")


class User(Base):
    """A coordinator who can sign in. Passwords are stored as salted scrypt hashes."""
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_id)
    email = Column(String, nullable=False, unique=True, index=True)
    name = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False, default="coordinator")   # admin | coordinator
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime, nullable=True)


class UserSession(Base):
    """A signed-in browser. Only a hash of the cookie value is stored."""
    __tablename__ = "user_sessions"

    id = Column(String, primary_key=True, default=gen_id)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)

    user = relationship("User")


class ChatAction(Base):
    """A change the assistant proposed. Nothing happens until a signed-in person confirms it."""
    __tablename__ = "chat_actions"

    id = Column(String, primary_key=True, default=gen_id)
    kind = Column(String, nullable=False)
    params = Column(Text, nullable=False)        # JSON
    summary = Column(String, nullable=False)
    status = Column(String, nullable=False, default="proposed")  # proposed | done | cancelled | failed
    result = Column(Text, nullable=True)         # JSON
    created_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    handled_at = Column(DateTime, nullable=True)


class InboxAttachment(Base):
    """A file sent with an outside request (referral letter, test results, images)."""
    __tablename__ = "inbox_attachments"

    id = Column(String, primary_key=True, default=gen_id)
    inbox_message_id = Column(String, ForeignKey("inbox_messages.id"), nullable=False, index=True)
    file_name = Column(String, nullable=False)
    content_type = Column(String, nullable=True)
    size_bytes = Column(Integer, nullable=False, default=0)
    storage_path = Column(String, nullable=False)
    text_excerpt = Column(Text, nullable=True)       # text read from a PDF, used by triage
    created_at = Column(DateTime, default=datetime.utcnow)


class AppSetting(Base):
    """Per-client settings (branding and automation), editable by an admin."""
    __tablename__ = "app_settings"

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=True)              # JSON
    updated_at = Column(DateTime, default=datetime.utcnow)


class ProviderProfile(Base):
    """Extra public details for a provider, e.g. imported from the NPPES NPI Registry."""
    __tablename__ = "provider_profiles"

    provider_id = Column(String, ForeignKey("providers.id"), primary_key=True)
    npi = Column(String, nullable=True, index=True)
    credential = Column(String, nullable=True)
    address = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    taxonomy = Column(String, nullable=True)
    source = Column(String, nullable=True)           # npi_registry | manual
    imported_at = Column(DateTime, default=datetime.utcnow)

    provider = relationship("Provider")


class ProviderCapacity(Base):
    """What matching needs to know beyond specialty and network: how soon they can see someone, and fit."""
    __tablename__ = "provider_capacity"

    provider_id = Column(String, ForeignKey("providers.id"), primary_key=True)
    wait_days = Column(Integer, nullable=True)          # days to the next new-patient appointment
    accepts_new = Column(Boolean, nullable=False, default=True)
    languages = Column(String, nullable=True)           # comma-separated, e.g. "English,Spanish"
    gender = Column(String, nullable=True)              # female | male | other
    telehealth = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime, default=datetime.utcnow)


class PatientPreference(Base):
    """What the patient asked for: used to rank providers, never to exclude in-network care silently."""
    __tablename__ = "patient_preferences"

    patient_id = Column(String, ForeignKey("patients.id"), primary_key=True)
    language = Column(String, nullable=True)
    provider_gender = Column(String, nullable=True)     # female | male
    max_distance_km = Column(Integer, nullable=True)
    telehealth_ok = Column(Boolean, nullable=False, default=False)
    notes = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow)
