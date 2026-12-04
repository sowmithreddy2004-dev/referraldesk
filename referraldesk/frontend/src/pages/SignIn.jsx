import React, { useState } from "react";
import { api } from "../api.js";

/**
 * Sign in, or create an account.
 * - First run with a setup code required: the admin setup form.
 * - Otherwise: "Sign in" and "Create account" tabs (create is hidden when the site turns sign-up off).
 */
export default function SignIn({ state, onSignedIn }) {
  const setup = state?.needs_setup && state?.setup_code_required;
  const canCreate = state?.signup_open !== false || state?.needs_setup;
  const linkCode = new URLSearchParams(window.location.search).get("setup") || "";
  const [mode, setMode] = useState(state?.needs_setup ? "create" : "signin");
  const [f, setF] = useState({ name: "", email: "", password: "", confirm: "", setup_code: linkCode });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const creating = setup || mode === "create";

  function switchTo(m) {
    setMode(m);
    setError(null);
    setF((x) => ({ ...x, password: "", confirm: "" }));
  }

  async function submit(e) {
    e.preventDefault();
    setError(null);
    if (creating && f.password !== f.confirm) { setError("The two passwords don't match."); return; }
    setBusy(true);
    try {
      let user;
      if (setup) user = await api.setup({ name: f.name, email: f.email, password: f.password, setup_code: f.setup_code || null });
      else if (mode === "create") user = await api.register({ name: f.name, email: f.email, password: f.password });
      else user = await api.login(f.email, f.password);
      if (linkCode) window.history.replaceState(null, "", window.location.pathname);
      onSignedIn(user);
    } catch (err) {
      setError(err.message);
    } finally { setBusy(false); }
  }

  return (
    <div className="signin">
      <form className="signin-card" onSubmit={submit}>
        <div className="brand brand-dark"><span className="brand-mark" aria-hidden="true">R</span><span className="brand-name">ReferralDesk</span></div>

        {!setup && canCreate && (
          <div className="auth-tabs" role="tablist" aria-label="Sign in or create an account">
            <button type="button" role="tab" aria-selected={mode === "signin"} className={mode === "signin" ? "on" : ""} onClick={() => switchTo("signin")}>Sign in</button>
            <button type="button" role="tab" aria-selected={mode === "create"} className={mode === "create" ? "on" : ""} onClick={() => switchTo("create")}>Create account</button>
          </div>
        )}

        <h1>{setup ? "Set up your account" : creating ? "Create your account" : "Welcome back"}</h1>
        <p className="muted">
          {setup ? "This site has no accounts yet. The first account you create is the admin."
            : creating ? "For referral coordinators. It takes a minute, and you go straight to your dashboard."
            : "Sign in to see what needs you today."}
        </p>

        {setup && linkCode && <p className="link-ok">Your setup code was filled in from the link. Just add your details below.</p>}
        {setup && !linkCode && (
          <label className="field"><span>Setup code</span>
            <input value={f.setup_code} onChange={set("setup_code")} required autoComplete="off" spellCheck="false" />
            <small className="muted">The one-time code you were given with this site.</small>
          </label>
        )}
        {creating && (
          <label className="field"><span>Your name</span><input value={f.name} onChange={set("name")} required minLength={2} autoComplete="name" autoFocus /></label>
        )}
        <label className="field"><span>Email</span><input type="email" value={f.email} onChange={set("email")} required autoComplete="username" autoFocus={!creating} /></label>
        <label className="field"><span>Password</span>
          <input type="password" value={f.password} onChange={set("password")} required minLength={creating ? 10 : 1} autoComplete={creating ? "new-password" : "current-password"} />
          {creating && <small className="muted">At least 10 characters. A short sentence works well.</small>}
        </label>
        {creating && (
          <label className="field"><span>Password again</span><input type="password" value={f.confirm} onChange={set("confirm")} required autoComplete="new-password" /></label>
        )}

        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn btn-primary btn-large signin-btn" disabled={busy}>
          {busy ? (creating ? "Creating your account…" : "Signing in…") : creating ? "Create account" : "Sign in"}
        </button>

        {!setup && canCreate && (
          <p className="muted small auth-switch">
            {mode === "signin"
              ? <>New here? <button type="button" className="linklike" onClick={() => switchTo("create")}>Create an account</button></>
              : <>Already have an account? <button type="button" className="linklike" onClick={() => switchTo("signin")}>Sign in</button></>}
          </p>
        )}
        {!creating && !canCreate && <p className="muted small">Need an account? Ask your admin to add you.</p>}
        <a className="track-link" href="/refer">Sending a referral? Use the public form</a>
      </form>
    </div>
  );
}
