# Sign-in

Coordinator screens and every internal API route need a signed-in account. Pages and routes for
people outside the office stay open: the public form (`/refer`), tracking (`/track`), the website
widget, the partner API and the email/fax/SMS webhooks.

## First run
When the site has no accounts, opening it shows **Set up your account**. The first person to fill it in
becomes the admin, and setup is closed for good once that account exists. Create it as soon as the site is up.

Optional: to require a one-time **setup code** (for example on a fresh database on a public address), put the
code's SHA-256 in `SETUP_CODE_SHA256` in `.github/workflows/deploy.yml` and deploy. Opening `/?setup=CODE`
then fills the code in.

## Create account
The sign-in page has **Sign in** and **Create account** tabs. Anyone can create a coordinator account and
goes straight to the Home dashboard (the very first account on a site becomes the admin). To close self
sign-up, set `ALLOW_SIGNUP=false` on the backend; the tab disappears and only an admin can add people.

Every sign-in, and every fresh visit while signed in, opens on the **Home** dashboard.

## Accounts
- Click your name at the bottom of the sidebar to change your password, see the team, and (admins) add
  people or switch accounts off. Switching an account off signs it out everywhere.
- Passwords are salted scrypt hashes. Sessions are random cookies (HttpOnly, SameSite=Lax, Secure on HTTPS)
  stored only as hashes, valid for `SESSION_DAYS` (default 7).
- Sign-in, account creation and setup are rate limited per address.
