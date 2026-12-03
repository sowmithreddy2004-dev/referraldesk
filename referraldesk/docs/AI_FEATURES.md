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
Open it from Home (the big "Tell ReferralDesk what to do" bar), the sidebar, the corner button, or press `C`.

**Voice:** press the microphone and speak. Chrome, Edge and Safari transcribe in the browser as you talk; other
browsers record a short clip and the Whisper service (`POST /api/assistant/transcribe`) turns it into text.
The speaker button reads replies aloud.

**Connect Claude:** Settings → Claude AI → paste the client's Claude API key → Save and test. The key is stored in
`app_settings`, never sent back to the browser (only its last 4 characters), and used for both triage and the
assistant. Choose Sonnet (default), Opus or Haiku. A server-wide `ANTHROPIC_API_KEY` env var also works.
Without a key the assistant runs in simple mode (set phrases); if Claude fails it falls back to simple mode and says why.

**What it can do** (Claude chains these as needed):
- Look up: overview, inbox, referrals by status/specialty/due time, a patient's referrals and history, why a
  referral is stuck, providers and the networks they take, partners, where requests come from.
- Change: create referrals; approve one request or every ready one; correct a request's patient, specialty or
  urgency; dismiss and reopen requests; change a referral's status, or many at once; assign a specific provider;
  add notes; add partners (shows the key once), switch them off or change trust.
- Go: open a screen or a patient's referral.

**Making changes:** with "Let the assistant make changes when asked" on (default), it carries changes out
straight away and reports them. Off: each change appears with a Confirm button. Either way every change is stored
in `chat_actions` and written into the referral's history with the person's name.

**Privacy:** with Claude connected, request text and patient names go to Anthropic. Use a Business Associate
Agreement (or Claude through your cloud provider) before real patient data.

## More AI features
| Feature | How it works | Needs |
|---|---|---|
| Reading scanned faxes and photos | Images and image-only PDFs are sent to Claude (vision) to be transcribed; the text fills in a missing patient or specialty and is shown under the file ("What was read from it"). | Claude key |
| Voicemail transcription | Recordings (webhook `POST /api/inbound/voicemail/<token>` with Twilio `RecordingUrl` or an `audio` file, or **Add a voicemail** in the inbox) are transcribed by the open-source Whisper model in the `transcriber` service (`faster-whisper`, `base.en`, CPU). The transcript becomes the request text; the audio is attached and playable. | `transcriber` deployment (`k8s/70-transcriber.yaml`, `TRANSCRIBE_URL`) |
| Drafted messages | **Ask for missing details** (inbox) and **Draft update to the referrer / patient** (referral). Claude writes them from the facts when connected, otherwise templates. Copy, open in your email app, or send. | Sending from the app needs `SMTP_HOST` (+ `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`) |
| Smarter matching | Score out of 100: availability 30, wait time 30, distance 25, patient preferences 15 (language, provider gender, telehealth). Skips providers who aren't taking new patients or are beyond the patient's travel limit. Every part is shown in the referral drawer. | Set wait time, languages etc. on Providers; preferences on the referral |
| At-risk referrals | Flags referrals that won't match on their own, have waited over a day, are due soon, or sit with a provider who has a long wait or stopped taking patients. Shown on cards, in the summary and via the assistant. | – |
| Daily summary | **Daily summary** screen (today, 7 or 30 days): volumes by channel, outcomes, time to a provider, busiest senders, at-risk list, and a written summary by Claude. Emailed to admins daily at `DAILY_SUMMARY_HOUR` (UTC) when email is set up. | Claude key for the written part |
