# Getting referrals from outside the office

Every outside request lands in the same Inbox and goes through the same triage as internal ones.
The coordinator manages all of this from the **Get referrals** screen.

| Way in | Who uses it | Address | Auto-creates? |
|---|---|---|---|
| Online referral form | Any clinic, or a patient referring themselves | `https://<site>/refer` (embed with `?embed=1`) | Never: always reviewed |
| Status tracking | Whoever sent the referral | `https://<site>/track/<code>` | – |
| Partner API | A partner's EHR or software | `POST /api/partner/referrals` with `X-API-Key` (JSON or FHIR R4 ServiceRequest) | Yes if the partner is trusted and triage is confident |
| Email | A partner's referral mailbox, via SendGrid/Mailgun inbound parse | `POST /api/inbound/email/<partner token>` | Same as API |
| Fax | A fax-to-text service | `POST /api/inbound/fax/<partner token>` | Same as API |
| Text message | An SMS number (Twilio and similar) | `POST /api/inbound/sms/<partner token>` | Same as API |
| CSV bulk upload | A practice sending a batch | Inbox → Import CSV | Same as internal |

## Safeguards
- Public form: honeypot field, per-IP rate limit (`PUBLIC_RATE_LIMIT`, default 10 an hour), consent box, contact details required, emergency notice. Never auto-creates.
- Partner API keys are stored only as SHA-256 hashes and shown once; keys and inbound addresses can be rotated, and partners switched off or marked "always review".
- The tracking page shows only a coarse status (Received, In review, Accepted, Scheduled, Closed) and never patient details. Codes are random UUIDs.
- Emergencies and duplicates are never auto-created, whatever the channel.
- **Partner management has no login, like the rest of this app.** Set `ADMIN_TOKEN` on the backend to require an `X-Admin-Token` header for `/api/partners`. Do this before real use; the UI does not send that header yet, so set it only once proper sign-in is added.

## Settings (backend env vars)
`ORG_NAME` (shown on the public pages), `PUBLIC_RATE_LIMIT`, `ADMIN_TOKEN`.

## Database
Two new tables, `referral_partners` and `external_submissions`, created on startup if missing and by Alembic `0003`. No existing table is changed.

## Example partner request
```bash
curl -X POST https://<site>/api/partner/referrals \
  -H "X-API-Key: rdk_..." -H "Content-Type: application/json" \
  -d '{"patient_first_name":"Maria","patient_last_name":"Gonzalez","specialty":"Cardiology",
       "urgency":"Routine","reason":"Palpitations for 3 weeks","external_id":"THEIR-123"}'
```
The reply contains a `tracking_id`, the triage result and, if one was created, the `referral_id`.
