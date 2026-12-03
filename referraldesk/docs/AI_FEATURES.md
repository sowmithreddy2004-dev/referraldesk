# ReferralDesk: intake inbox, AI triage and assistant

## What was added
| Piece | Where | Purpose |
|---|---|---|
| Multi-channel intake | `POST /api/inbox/ingest`, `/api/inbox/fhir`, `/api/inbox/import-csv`, `/api/inbox/simulate` | Fax, email, patient portal, voicemail, EHR (FHIR ServiceRequest) and CSV bulk all land in one inbox |
| AI triage | `backend/ai.py` `triage()` | Extracts patient, specialty and urgency, scores confidence, flags duplicates and possible emergencies |
| Automatic referral creation | `inbox_routes.process_message` | High-confidence, non-urgent-emergency, non-duplicate requests become referrals with no human step |
| Review queue | Inbox tab | Everything else waits for Approve or Dismiss |
| Assistant | `backend/assistant.py`, `ChatPanel.jsx` | Answers questions and runs the app: see below |
| Match explanation | `GET /api/referrals/{id}/match-explanation` | Shows why each provider was kept or excluded |

Also: text in attached PDF referral letters is read to fill in a missing patient or specialty (flagged for checking).

## Safety design (what to say in Q&A)
1. The model only proposes. Patient ids, specialties and statuses are re-validated against the database in code.
2. Inbound text is untrusted. It is passed as data and the output is parsed as strict JSON, so text such as "ignore previous instructions" cannot create anything (covered by a test).
3. Emergencies (e.g. chest pain, STAT) and duplicates are never auto-created.
4. The assistant cannot change anything on its own: change tools store a proposal and a signed-in person must press Confirm (proposals expire after an hour, and API keys it creates are never stored in the log).
5. The system works with no AI at all (rules mode), so the demo never depends on an external API.
6. It does administrative routing only and gives no medical advice.

## AI providers (env vars on the backend deployment)
| `AI_PROVIDER` | Needs | Notes |
|---|---|---|
| `rules` (default with no key) | nothing | Deterministic keyword and name matching |
| `anthropic` | `ANTHROPIC_API_KEY` (store in Secret Manager or a K8s Secret) | Claude through the Anthropic API |
| `vertex` | `GCP_PROJECT`, `VERTEX_REGION`, role `roles/aiplatform.user` on the Workload Identity GSA | Claude through Vertex AI. No API key, stays inside Google Cloud. NOT tested live from this session |

Other settings: `AI_MODEL` (default `claude-sonnet-5-5`; for Vertex use the model id shown in Model Garden), `AUTO_CREATE=true|false`, `AUTO_CREATE_THRESHOLD` (default 0.85).

## Database
A new table `inbox_messages`. The app creates it on startup if missing; Alembic `0002` creates it too and skips if it exists. No existing table is changed.

## Run the tests
    cd backend && pip install -r requirements.txt pytest && python -m pytest tests -q

## Demo script (2 minutes)
1. Inbox tab, click "Simulate incoming messages": messages arrive from fax, email, portal, voicemail and EHR.
2. Point at the source badges, the "what the system understood" box and the confidence bar.
3. Show an Auto-created item, then switch to Board and watch it move Matching to Scheduled.
4. Show the emergency voicemail: flagged, not auto-created. Approve or dismiss one.
5. Open the assistant: "Refer Daniel Okafor to endocrinology, urgent", click Approve and create.
6. Ask "Why is Aisha's orthopedics referral stuck?" to show matching explained.

## The assistant
Open it with the button in the corner or press `C`. It works with Claude when an AI provider is set, and with
a rule-based reader otherwise.

- **Ask:** overview and stats, what's in the inbox, overdue or due-soon referrals, a patient's referrals,
  why a referral is stuck, where requests come from, partners.
- **Do (after you press Confirm):** create a referral, approve one inbox request or all ready ones, dismiss a
  request, change a referral's status, add a partner (shows its key once), switch a partner on or off or change trust.
- **Go:** open the inbox, referrals or get-referrals screen, or a patient's referral.
