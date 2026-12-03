import React, { useState } from "react";
import { api } from "../api.js";

/** Sign-in, or first-run setup of the admin account when the site has no users yet. */
export default function SignIn({ state, onSignedIn }) {
  const setup = state?.needs_setup;
  // A setup link (…/?setup=CODE) fills the code in, so the first person only types their own details.
  const linkCode = new URLSearchParams(window.location.search).get("setup") || "";
  const [f, setF] = useState({ name: "", email: "", password: "", confirm: "", setup_code: linkCode });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setError(null);
    if (setup && f.password !== f.confirm) { setError("The two passwords don't match."); return; }
    setBusy(true);
    try {
      const user = setup
        ? await api.setup({ name: f.name, email: f.email, password: f.password, setup_code: f.setup_code || null })
        : await api.login(f.email, f.password);
      if (linkCode) window.history.replaceState(null, "", window.location.pathname);
      onSignedIn(user);
    } catch (err) {
      setError(err.message);
    } finally { setBusy(false); }
  }

  return (
    <div className="signin">
      <form className="signin-card" onSubmit={submit}>
        <div className="brand brand-dark">
          <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
            <rect x="1" y="1" width="24" height="24" rx="7" fill="none" stroke="currentColor" strokeWidth="2" />
            <path d="M7 13h7m0 0-3-3m3 3-3 3M17 8v10" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span>ReferralDesk</span>
        </div>
        <h1>{setup ? "Set up your account" : "Sign in"}</h1>
        <p className="muted">
          {setup ? "This site has no accounts yet. The first account you create is the admin, who can add the rest of the team."
            : "For referral coordinators. Sending a referral? Use the public form instead."}
        </p>

        {setup && state?.setup_code_required && linkCode && (
          <p className="link-ok">Your setup code was filled in from the link. Just add your details below.</p>
        )}
        {setup && state?.setup_code_required && !linkCode && (
          <label className="field"><span>Setup code</span>
            <input value={f.setup_code} onChange={set("setup_code")} required autoComplete="off" spellCheck="false" />
            <small className="muted">The one-time code you were given with this site, or open your setup link instead.</small>
          </label>
        )}
        {setup && (
          <label className="field"><span>Your name</span><input value={f.name} onChange={set("name")} required minLength={2} autoComplete="name" /></label>
        )}
        <label className="field"><span>Email</span><input type="email" value={f.email} onChange={set("email")} required autoComplete="username" autoFocus={!setup} /></label>
        <label className="field"><span>Password</span>
          <input type="password" value={f.password} onChange={set("password")} required minLength={setup ? 10 : 1} autoComplete={setup ? "new-password" : "current-password"} />
          {setup && <small className="muted">At least 10 characters. A short sentence works well.</small>}
        </label>
        {setup && (
          <label className="field"><span>Password again</span><input type="password" value={f.confirm} onChange={set("confirm")} required autoComplete="new-password" /></label>
        )}

        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn btn-primary btn-large signin-btn" disabled={busy}>
          {busy ? (setup ? "Creating…" : "Signing in…") : setup ? "Create account and sign in" : "Sign in"}
        </button>
        {!setup && <p className="muted small">Forgot your password? Ask your admin to set a new one for you.</p>}
        <a className="track-link" href="/refer">Go to the public referral form</a>
      </form>
    </div>
  );
}
