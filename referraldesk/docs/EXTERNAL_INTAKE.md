# Getting referrals from outside the office

Every outside request lands in the same Inbox and goes through the same triage as internal ones.
The coordinator manages all of this from the **Get referrals** screen.

| Way in | Who uses it | Address | Auto-creates? |
|---|---|---|---|
| Website widget | Any website: a clinic's, yours, a patient portal | `<script src="https://<site>/widget.js" async></script>` | Yes, when the patient is verified (below) |
| Online referral form | Any clinic, or a patient referring themselves | `https://<site>/refer` | Yes, when the patient is verified |
| Your own web form | A site that keeps its own form | `POST /api/public/referrals` (CORS open, no key) | Yes, when the patient is verified |
| Status tracking | Whoever sent the referral | `https://<site>/track/<code>` | – |
| Partner API | A partner's EHR or software | `POST /api/partner/referrals` with `X-API-Key` (JSON or FHIR R4 ServiceRequest) | Yes if the partner is trusted and triage is confident |
| Email | A partner's referral mailbox, via SendGrid/Mailgun inbound parse | `POST /api/inbound/email/<partner token>` | Same as API |
| Fax | A fax-to-text service | `POST /api/inbound/fax/<partner token>` | Same as API |
| Text message | An SMS number (Twilio and similar) | `POST /api/inbound/sms/<partner token>` | Same as API |
| CSV bulk upload | A practice sending a batch | Inbox → Import CSV | Same as internal |

## Website widget
One script tag adds a "Request a referral" button to any page. Options on the tag: `data-label`, `data-color`,
`data-position="left"`, `data-button="false"`. Put `<div data-referraldesk-form></div>` on a page for an inline
form, or call `ReferralDesk.open()` from your own button. The form records which website it was sent from.
A sample clinic page is at `/widget-demo.html`.

## When public requests become referrals on their own
Only when all of these hold: the patient is already on file and **both name and date of birth match exactly**,
the specialty is clear, triage is confident, it is not a possible emergency, and the patient has no open referral
for that specialty. Everything else waits in the inbox. If the patient is new, the coordinator can **Add as new
patient** from the inbox item, then approve. Set `PUBLIC_AUTO_CREATE=false` to review every public request.

## Safeguards
- Public form: honeypot field, per-IP rate limit (`PUBLIC_RATE_LIMIT`, default 10 an hour), consent box, contact details required, emergency notice.
- Partner API keys are stored only as SHA-256 hashes and shown once; keys and inbound addresses can be rotated, and partners switched off or marked "always review".
- The tracking page shows only a coarse status (Received, In review, Accepted, Scheduled, Closed) and never patient details. Codes are random UUIDs.
- Emergencies and duplicates are never auto-created, whatever the channel.
- Partner management needs a signed-in coordinator (see `SIGN_IN.md`).

## Settings (backend env vars)
`ORG_NAME` (shown on the public pages), `PUBLIC_RATE_LIMIT`, `PUBLIC_AUTO_CREATE`.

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
