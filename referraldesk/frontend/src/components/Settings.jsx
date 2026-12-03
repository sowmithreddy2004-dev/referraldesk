import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { applyBrand, useToast } from "../ui.jsx";

const SWATCHES = ["#1b5fc1", "#0f766e", "#7c3aed", "#b42318", "#a15c07", "#1d4ed8", "#0e7490", "#334155"];

export default function Settings({ user, onSaved }) {
  const toast = useToast();
  const [s, setS] = useState(null);
  const [saved, setSaved] = useState(null);
  const [busy, setBusy] = useState(false);
  const admin = user.role === "admin";

  useEffect(() => { api.settings().then((x) => { setS(x); setSaved(x); }).catch((e) => toast(e.message, "error")); }, [toast]);
  if (!s) return <div className="page"><p className="muted">Loading…</p></div>;

  const set = (k) => (e) => setS({ ...s, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const dirty = JSON.stringify(s) !== JSON.stringify(saved);

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const patch = {};
      for (const k of Object.keys(s)) if (s[k] !== saved[k]) patch[k] = k === "auto_create_threshold" ? Number(s[k]) : s[k];
      const out = await api.saveSettings(patch);
      setS(out); setSaved(out);
      onSaved(out);
      toast("Settings saved");
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  return (
    <div className="page page-narrow">
      <header className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="lede">Make ReferralDesk this client's own: their name and colours on every page senders see, and how much happens automatically.
            {!admin && " Only an admin can change these."}</p>
        </div>
      </header>

      <form onSubmit={save}>
        <fieldset className="channel settings-group" disabled={!admin}>
          <legend>Branding</legend>
          <div className="settings-grid">
            <label className="field"><span>Organisation name</span><input value={s.org_name} onChange={set("org_name")} required minLength={2} /></label>
            <label className="field"><span>Phone for senders (optional)</span><input value={s.contact_phone} onChange={set("contact_phone")} placeholder="e.g. 713-555-0100" /></label>
            <div className="field">
              <span>Brand colour</span>
              <div className="swatches">
                {SWATCHES.map((c) => (
                  <button type="button" key={c} className={`swatch ${s.brand_color === c ? "on" : ""}`} style={{ background: c }}
                    aria-label={`Use ${c}`} onClick={() => { setS({ ...s, brand_color: c }); applyBrand(c); }} />
                ))}
                <input type="color" value={s.brand_color} aria-label="Custom colour" onChange={(e) => { set("brand_color")(e); applyBrand(e.target.value); }} />
              </div>
            </div>
            <label className="field"><span>Logo address (optional, https)</span><input value={s.logo_url} onChange={set("logo_url")} placeholder="https://…/logo.png" /></label>
            <label className="field field-wide"><span>Intro on the referral form</span><textarea rows={2} value={s.form_intro} onChange={set("form_intro")} maxLength={400} /></label>
            <label className="field field-wide"><span>Emergency notice</span><input value={s.emergency_notice} onChange={set("emergency_notice")} maxLength={300} /></label>
            <label className="field"><span>Promised review time</span><input value={s.review_time} onChange={set("review_time")} maxLength={60} /><small className="muted">Shown to senders, e.g. "one business day".</small></label>
          </div>
          <div className="brand-preview" style={{ "--p": s.brand_color }}>
            {s.logo_url && <img src={s.logo_url} alt="" />}
            <b>{s.org_name}</b>
            <span className="preview-btn">Send referral</span>
            <a href="/refer" target="_blank" rel="noreferrer">Open the form</a>
          </div>
        </fieldset>

        <fieldset className="channel settings-group" disabled={!admin}>
          <legend>Automation</legend>
          <label className="setting-row">
            <input type="checkbox" checked={s.auto_create} onChange={set("auto_create")} />
            <span><b>Create referrals automatically when a request is clear</b><br />
              <span className="muted">Patient and specialty known, confident, not a possible emergency, not a duplicate. Off: every request waits for review.</span></span>
          </label>
          <label className="setting-row">
            <span className="threshold">
              <b>How sure it must be: {Math.round(s.auto_create_threshold * 100)}%</b>
              <input type="range" min="0.6" max="1" step="0.05" value={s.auto_create_threshold} disabled={!s.auto_create || !admin}
                onChange={set("auto_create_threshold")} />
              <span className="muted">Higher means fewer automatic referrals and more for you to review.</span>
            </span>
          </label>
          <label className="setting-row">
            <input type="checkbox" checked={s.public_auto_create} onChange={set("public_auto_create")} disabled={!s.auto_create || !admin} />
            <span><b>Also for the public form and website widget</b><br />
              <span className="muted">Only when the patient's name and date of birth both match a record exactly.</span></span>
          </label>
        </fieldset>

        <AiSection s={s} set={set} admin={admin} onKeySaved={(out) => { setS(out); setSaved(out); }} />

        <DemoTools />

        {admin && (
          <div className="settings-actions">
            <button className="btn btn-primary" disabled={busy || !dirty}>{busy ? "Saving…" : "Save settings"}</button>
            {dirty && <button type="button" className="btn btn-quiet" onClick={() => { setS(saved); applyBrand(saved.brand_color); }}>Undo changes</button>}
          </div>
        )}
      </form>
    </div>
  );
}

function AiSection({ s, set, admin, onKeySaved }) {
  const toast = useToast();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState(null);
  const connected = s.anthropic_key_set || s.anthropic_key_from_server;

  async function saveKey(value) {
    setBusy(true);
    setTest(null);
    try {
      const out = await api.saveSettings({ anthropic_api_key: value });
      onKeySaved(out);
      setKey("");
      if (value) {
        const t = await api.testAi();
        setTest(t);
        toast(t.ok ? "Claude is connected" : `Saved, but Claude didn't answer: ${t.detail}`, t.ok ? "ok" : "warn");
      } else {
        toast("Key removed. The assistant is back in simple mode.");
      }
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  async function runTest() {
    setBusy(true);
    try { setTest(await api.testAi()); } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  return (
    <fieldset className="channel settings-group" disabled={!admin}>
      <legend>Claude AI</legend>
      <div className={`ai-status ${connected && test?.ok !== false ? "on" : ""} ${test?.ok === false ? "bad" : ""}`}>
        {!connected && <>Not connected. The assistant works in simple mode and only understands set phrases.</>}
        {connected && test?.ok === false && <>A key is saved{s.anthropic_key_hint ? ` (${s.anthropic_key_hint})` : ""}, but Claude turned it down: {test.detail}. Check the key and save it again.</>}
        {connected && test?.ok === true && <>Claude is connected and answering ({test.model}). Triage and the assistant use it.</>}
        {connected && !test && <>A key is saved{s.anthropic_key_hint ? ` (${s.anthropic_key_hint})` : " on the server"}. Triage and the assistant use it. Press Test now to check it works.</>}
      </div>
      <div className="key-row">
        <label className="field">
          <span>{connected ? "Replace the Claude API key" : "Claude API key"}</span>
          <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-…" autoComplete="off" spellCheck="false" />
        </label>
        <button type="button" className="btn btn-primary" disabled={busy || !key.trim()} onClick={() => saveKey(key.trim())}>{busy ? "Checking…" : "Save and test"}</button>
        {connected && s.anthropic_key_set && <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => saveKey("")}>Remove key</button>}
      </div>
      <p className="muted small">Get a key at console.anthropic.com under API keys. It's stored on your server and never shown again.</p>
      {connected && (
        <div className="settings-grid">
          <label className="field">
            <span>Model</span>
            <select value={s.ai_model} onChange={set("ai_model")}>
              {(s.ai_models || []).map((m) => <option key={m} value={m}>{m === "claude-sonnet-5-5" ? "Claude Sonnet 5.5 (recommended)" : m === "claude-opus-5-5" ? "Claude Opus 5.5 (most capable, slower)" : "Claude Haiku 5.5 (fastest, cheapest)"}</option>)}
            </select>
          </label>
          <div className="field">
            <span>Connection</span>
            <div><button type="button" className="btn btn-small" disabled={busy} onClick={runTest}>Test now</button>
              {test && <span className={test.ok ? "text-ok" : "text-late"}> {test.ok ? `Working (${test.model})` : test.detail}</span>}</div>
          </div>
        </div>
      )}
      <label className="setting-row">
        <input type="checkbox" checked={s.assistant_auto_apply} onChange={set("assistant_auto_apply")} />
        <span><b>Let the assistant make changes when asked</b><br />
          <span className="muted">It approves, creates and updates straight away and reports what it did; every change goes into the referral history.
            Off: it shows each change with a Confirm button first.</span></span>
      </label>
      <p className="privacy">With Claude connected, request text and patient names are sent to Anthropic to be read. Before using real patient data, make sure your organisation has a Business Associate Agreement with Anthropic (or use Claude through your cloud provider under your agreement there).</p>
    </fieldset>
  );
}

function DemoTools() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  async function run(fn, msg) {
    setBusy(true);
    try { const r = await fn(); toast(msg(r)); } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }
  return (
    <fieldset className="channel settings-group">
      <legend>Demo tools</legend>
      <p className="muted">For demos and load tests. These add made-up data.</p>
      <div className="head-actions">
        <button type="button" className="btn btn-small" disabled={busy}
          onClick={() => run(() => api.simulateIntake(6), (r) => `${r.ingested} requests arrived: ${r.auto_created} became referrals, ${r.needs_review} to review`)}>
          Simulate incoming requests
        </button>
        <button type="button" className="btn btn-small" disabled={busy}
          onClick={() => run(() => api.simulateBurst(10), () => "10 referrals queued for matching (load test)")}>
          Simulate 10 referrals at once
        </button>
      </div>
    </fieldset>
  );
}
