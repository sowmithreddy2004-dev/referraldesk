# Selling to clients, and open data

## Making it each client's own (Settings screen, admins only)
- **Branding:** organisation name, brand colour, logo, form intro, emergency notice, phone for senders and
  promised review time. These show on the public form, tracking page, website widget button and in the app.
- **Automation:** create referrals automatically or not, how sure triage must be (60–100%), and whether
  verified public/widget requests may become referrals on their own.
- Stored in the `app_settings` table, so one build serves every client: deploy one copy per client and set
  these once.

## Files from senders
The public form and website widget accept up to 5 files (PDF, images, Word, text; 10 MB each). Email webhooks
also keep attachments. Files show on the inbox item and become documents on the referral once it is created.
Text in attached PDFs is read: if the message itself didn't say who the patient is or which specialty, triage
fills that in from the letter and flags it for checking (it never creates a referral from that alone).
Files are served only to signed-in users, with their type taken from the file extension, never from the uploader.

## Open, real-time data (no keys needed)
| Source | Used for | Where |
|---|---|---|
| NPPES NPI Registry (CMS) | Find real specialists by specialty and ZIP/city, add them to the directory | Providers → Find real providers |
| US Census Geocoder | Map coordinates for imported providers' addresses, used for distance in matching | automatic on import |
| NLM Clinical Tables, ICD-10-CM | Diagnosis code lookup while reviewing a request; the code goes into the referral notes | Inbox → Diagnosis code |
