# Sign-in

Coordinator screens and every internal API route need a signed-in account. Pages and routes for
people outside the office stay open: the public form (`/refer`), tracking (`/track`), the website
widget, the partner API and the email/fax/SMS webhooks.

## First run
When the site has no accounts, opening it shows **Set up your account**. The first account is the admin.
On the deployed site this needs a one-time **setup code**: the backend only stores its SHA-256
(`SETUP_CODE_SHA256`, set by the deploy workflow), so the repository never contains the code itself.
Once an account exists, setup is closed for good.

To issue a new code (for example on a fresh database), generate a long random string, put its SHA-256 in
`SETUP_CODE_SHA256` in `.github/workflows/deploy.yml`, and deploy.

## Accounts
- Click your name at the bottom of the sidebar to change your password, see the team, and (admins) add
  people or switch accounts off. Switching an account off signs it out everywhere.
- Passwords are salted scrypt hashes. Sessions are random cookies (HttpOnly, SameSite=Lax, Secure on HTTPS)
  stored only as hashes, valid for `SESSION_DAYS` (default 7).
- Sign-in and setup are rate limited per address.
