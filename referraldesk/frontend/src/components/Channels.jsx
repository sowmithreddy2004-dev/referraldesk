import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { copyText, timeAgo, useToast } from "../ui.jsx";

const ORIGIN = typeof window !== "undefined" ? window.location.origin : "";

export default function Channels({ onChanged }) {
  const toast = useToast();
  const [summary, setSummary] = useState(null);
  const [partners, setPartners] = useState([]);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([api.intakeSummary(), api.listPartners()]);
      setSummary(s);
      setPartners(p);
      setError(null);
    } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const formUrl = `${ORIGIN}/refer`;
  const embed = `<iframe src="${formUrl}?embed=1" title="Send a referral" style="width:100%;min-height:980px;border:0"></iframe>`;
  const by = summary?.by_channel || {};

  return (
    <div className="page page-narrow">
      <header className="page-head">
        <div>
          <h1>Get referrals</h1>
          <p className="lede">
            Clinics, hospitals and patients can send referrals in several ways. Everything arrives in your inbox,
            is read automatically, and waits for you unless it comes from a trusted partner and is clear.
          </p>
        </div>
      </header>
      {error && <div className="banner banner-error">{error}</div>}

      <section className="channel">
        <div className="channel-head">
          <h2>Online referral form</h2>
          <span className="channel-count">{by.web_form || 0} received</span>
        </div>
        <p>A public page anyone can fill in, no account needed. Clinics refer a patient; patients can refer themselves.
          Senders get a tracking code to check progress. These always wait for your review.</p>
        <div className="copy-row">
          <code>{formUrl}</code>
          <button className="btn btn-small" onClick={() => copyText(formUrl, toast)}>Copy link</button>
          <a className="btn btn-small btn-quiet" href="/refer" target="_blank" rel="noreferrer">Open form</a>
        </div>
        <details className="howto">
          <summary>Put the form on your website</summary>
          <p>Paste this where the form should appear:</p>
          <div className="code-block"><pre>{embed}</pre><button className="btn btn-small btn-quiet" onClick={() => copyText(embed, toast)}>Copy</button></div>
          <p className="muted small">Also works as a link in email signatures, fax cover sheets and letters to referring practices.</p>
        </details>
      </section>

      <Partners partners={partners} reload={load} onChanged={onChanged} by={by} />

      <section className="channel">
        <div className="channel-head">
          <h2>Bulk upload</h2>
          <span className="channel-count">{by.csv || 0} received</span>
        </div>
        <p>For a practice sending a batch: upload a CSV with a <code>body</code> column (and optional <code>source</code>, <code>sender</code>, <code>subject</code>) from the Inbox with <b>Import CSV</b>.</p>
      </section>
    </div>
  );
}

function Partners({ partners, reload, onChanged, by }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [trusted, setTrusted] = useState(true);
  const [created, setCreated] = useState(null); // holds the one-time key
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(null);

  async function add(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const p = await api.createPartner({ name, contact_email: email || null, trusted });
      setCreated(p);
      setOpen(p.id);
      setName(""); setEmail("");
      await reload();
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  async function rotate(p) {
    if (!window.confirm(`Issue a new key for ${p.name}? The current key and inbound addresses stop working immediately.`)) return;
    try {
      const np = await api.rotatePartnerKey(p.id);
      setCreated(np);
      setOpen(np.id);
      await reload();
    } catch (err) { toast(err.message, "error"); }
  }

  async function patch(p, change, msg) {
    try { await api.updatePartner(p.id, change); toast(msg); await reload(); } catch (err) { toast(err.message, "error"); }
  }

  async function sendTest(p) {
    try {
      const res = await fetch("/api/partner/referrals", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-API-Key": p.api_key },
        body: JSON.stringify({ patient_first_name: "Maria", patient_last_name: "Gonzalez", specialty: "Dermatology",
          reason: "Test from the setup screen: changing mole on left arm", external_id: "TEST-1" }),
      });
      const j = await res.json();
      if (!res.ok) throw new Error(j.detail || "Test failed");
      toast(`Test referral arrived: ${j.inbox_status}`);
      onChanged();
      reload();
    } catch (err) { toast(err.message, "error"); }
  }

  const partnerTotal = (by.partner_api || 0) + (by.ehr_fhir || 0) + (by.email || 0) + (by.fax || 0) + (by.sms || 0);

  return (
    <section className="channel">
      <div className="channel-head">
        <h2>Partner connections</h2>
        <span className="channel-count">{partnerTotal} received</span>
      </div>
      <p>For practices and hospitals that refer often. Each partner gets its own key for EHR or software integrations,
        plus private email, fax and text addresses. You can see who sent what, and switch a partner off at any time.</p>

      <form className="add-partner" onSubmit={add}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Practice or hospital name" required minLength={2} aria-label="Partner name" />
        <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Contact email (optional)" type="email" aria-label="Contact email" />
        <label className="toggle" title="Clear, routine requests from trusted partners become referrals without review">
          <input type="checkbox" checked={trusted} onChange={(e) => setTrusted(e.target.checked)} /> Trusted
        </label>
        <button className="btn btn-primary btn-small" disabled={busy || name.trim().length < 2}>Add partner</button>
      </form>

      {created && (
        <div className="key-once" role="alert">
          <p><b>Key for {created.name}.</b> Copy it now: it is shown only once and cannot be recovered.</p>
          <div className="copy-row"><code>{created.api_key}</code><button className="btn btn-small" onClick={() => copyText(created.api_key, toast)}>Copy key</button></div>
          <div className="key-actions">
            <button className="btn btn-small btn-quiet" onClick={() => sendTest(created)}>Send a test referral</button>
            <button className="btn btn-small btn-quiet" onClick={() => setCreated(null)}>I've saved it</button>
          </div>
        </div>
      )}

      {partners.length === 0 ? (
        <p className="muted">No partners yet. Add the practices that send you referrals most often.</p>
      ) : (
        <ul className="partners">
          {partners.map((p) => (
            <li key={p.id} className={p.active ? "" : "partner-off"}>
              <div className="partner-row">
                <button className="partner-name" onClick={() => setOpen(open === p.id ? null : p.id)} aria-expanded={open === p.id}>
                  <b>{p.name}</b>
                  <span className="muted">{p.submissions} sent{p.last_used_at ? `, last ${timeAgo(p.last_used_at)}` : ""}</span>
                </button>
                <span className={`state ${p.active ? (p.trusted ? "state-trusted" : "state-review") : "state-dismissed"}`}>
                  {!p.active ? "Switched off" : p.trusted ? "Trusted" : "Always reviewed"}
                </span>
              </div>
              {open === p.id && <PartnerSetup p={p} onRotate={() => rotate(p)} onPatch={patch} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function PartnerSetup({ p, onRotate, onPatch }) {
  const toast = useToast();
  const base = `${ORIGIN}/api`;
  const rows = [
    ["Software or EHR (API)", `${base}/partner/referrals`, "POST JSON or a FHIR ServiceRequest with the header X-API-Key"],
    ["Email", `${base}/inbound/email/${p.inbound_token}`, "Set as the inbound-parse webhook (SendGrid, Mailgun) for an address such as referrals@yourdomain"],
    ["Fax", `${base}/inbound/fax/${p.inbound_token}`, "Set as the delivery webhook in your fax-to-text service"],
    ["Text message", `${base}/inbound/sms/${p.inbound_token}`, "Set as the incoming-message webhook on your SMS number (Twilio and similar)"],
  ];
  const curl = `curl -X POST ${base}/partner/referrals \\
  -H "X-API-Key: <their key>" -H "Content-Type: application/json" \\
  -d '{"patient_first_name":"Maria","patient_last_name":"Gonzalez",
       "specialty":"Cardiology","urgency":"Routine",
       "reason":"Palpitations for 3 weeks","external_id":"THEIR-123"}'`;
  return (
    <div className="partner-setup">
      <dl className="endpoints">
        {rows.map(([label, url, how]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              <div className="copy-row"><code>{url}</code><button className="btn btn-small btn-quiet" onClick={() => copyText(url, toast)}>Copy</button></div>
              <span className="muted small">{how}</span>
            </dd>
          </div>
        ))}
      </dl>
      <details className="howto">
        <summary>Example request for their developers</summary>
        <div className="code-block"><pre>{curl}</pre><button className="btn btn-small btn-quiet" onClick={() => copyText(curl, toast)}>Copy</button></div>
        <p className="muted small">The reply includes a tracking code, the triage result and, if it was created, the referral id.</p>
      </details>
      <div className="partner-actions">
        <span className="muted small">Key starts with <code>{p.key_prefix}</code></span>
        <button className="btn btn-small btn-quiet" onClick={() => onPatch(p, { trusted: !p.trusted }, p.trusted ? "Their requests will always wait for review" : "Clear requests from this partner now become referrals automatically")}>
          {p.trusted ? "Always review their requests" : "Mark as trusted"}
        </button>
        <button className="btn btn-small btn-quiet" onClick={onRotate}>Issue a new key</button>
        <button className="btn btn-small btn-quiet btn-danger" onClick={() => onPatch(p, { active: !p.active }, p.active ? `${p.name} switched off` : `${p.name} switched on`)}>
          {p.active ? "Switch off" : "Switch on"}
        </button>
      </div>
    </div>
  );
}
