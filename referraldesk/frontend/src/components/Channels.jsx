import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon, copyText, timeAgo, useToast } from "../ui.jsx";

const ORIGIN = typeof window !== "undefined" ? window.location.origin : "";

const WAYS = [
  { key: "website", icon: "globe", title: "Add a button to a website",
    text: "A “Request a referral” button for your site, a clinic's site or a patient portal. One line of code.",
    count: (by) => by.web_form || 0 },
  { key: "link", icon: "link", title: "Share your referral form",
    text: "A link to send by email, put on letters and fax covers, or share with patients. No code.",
    count: () => null },
  { key: "partner", icon: "plug", title: "Connect a practice or hospital",
    text: "Give a clinic or EHR its own connection: software, email, fax, text and voicemail all come straight in.",
    count: (by) => (by.partner_api || 0) + (by.ehr_fhir || 0) + (by.email || 0) + (by.fax || 0) + (by.sms || 0) + (by.voicemail || 0) },
  { key: "upload", icon: "upload", title: "Add requests yourself",
    text: "Import a spreadsheet of referrals, or upload a voicemail to have it transcribed.",
    count: (by) => by.csv || 0 },
];

export default function Channels({ onChanged }) {
  const [summary, setSummary] = useState(null);
  const [partners, setPartners] = useState([]);
  const [panel, setPanel] = useState(null); // { way, partner? }

  const load = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([api.intakeSummary(), api.listPartners()]);
      setSummary(s);
      setPartners(p);
    } catch { /* shown as empty */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  const by = summary?.by_channel || {};
  const total = Object.values(by).reduce((a, b) => a + b, 0);

  return (
    <div className="page page-narrow">
      <header className="page-head">
        <div>
          <h1>Get referrals</h1>
          <p className="lede">Choose how clinics and patients reach you. Whichever way they send it, it lands in your inbox and is read automatically.</p>
        </div>
      </header>

      <div className="ways">
        {WAYS.map((w) => {
          const n = w.count(by);
          return (
            <button key={w.key} className="way" onClick={() => setPanel({ way: w.key })}>
              <span className="way-icon"><Icon name={w.icon} size={22} /></span>
              <b>{w.title}</b>
              <span className="way-text">{w.text}</span>
              <span className="way-foot">
                {n ? <span className="way-count">{n} received</span> : <span className="muted small">{n === null ? "Ready to share" : "Not used yet"}</span>}
                <span className="way-go">Set up</span>
              </span>
            </button>
          );
        })}
      </div>

      <section className="partners-block">
        <div className="block-head">
          <h2>Connected practices</h2>
          <button className="btn btn-small" onClick={() => setPanel({ way: "partner" })}><Icon name="plus" size={16} /> Connect one</button>
        </div>
        {partners.length === 0 ? (
          <p className="muted">None yet. Connect the clinics that refer to you most, so their referrals arrive without anyone retyping them.</p>
        ) : (
          <ul className="partner-list">
            {partners.map((p) => (
              <li key={p.id}>
                <button onClick={() => setPanel({ way: "partner", partner: p })}>
                  <b>{p.name}</b>
                  <span className="muted small">{p.submissions} sent{p.last_used_at ? `, last ${timeAgo(p.last_used_at)}` : ""}</span>
                  <span className={`state ${p.active ? (p.trusted ? "state-trusted" : "state-review") : "state-dismissed"}`}>
                    {!p.active ? "Off" : p.trusted ? "Trusted" : "Always reviewed"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {total > 0 && <p className="muted small">{total} requests received through these channels so far.</p>}
      </section>

      {panel && (
        <Panel onClose={() => setPanel(null)} title={WAYS.find((w) => w.key === panel.way).title}>
          {panel.way === "website" && <WebsiteSetup />}
          {panel.way === "link" && <LinkSetup org={summary?.org_name} />}
          {panel.way === "partner" && <PartnerSetup initial={panel.partner} reload={load} onChanged={onChanged} />}
          {panel.way === "upload" && <UploadSetup onChanged={() => { load(); onChanged(); }} />}
        </Panel>
      )}
    </div>
  );
}

function Panel({ title, onClose, children }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="scrim scrim-drawer" onClick={onClose}>
      <aside className="drawer setup" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <button className="drawer-close" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button>
        <h2 className="setup-title">{title}</h2>
        {children}
      </aside>
    </div>
  );
}

function Step({ n, title, children }) {
  return (
    <section className="step">
      <span className="step-n">{n}</span>
      <div><h3>{title}</h3>{children}</div>
    </section>
  );
}

function CodeBox({ code }) {
  const toast = useToast();
  return (
    <div className="code-block"><pre>{code}</pre><button className="btn btn-small btn-quiet" onClick={() => copyText(code, toast)}>Copy</button></div>
  );
}

function WebsiteSetup() {
  const [style, setStyle] = useState("button");
  const [label, setLabel] = useState("Request a referral");
  const attrs = label !== "Request a referral" ? ` data-label="${label.replace(/"/g, "")}"` : "";
  const code = {
    button: `<script src="${ORIGIN}/widget.js"${attrs} async></script>`,
    inline: `<div data-referraldesk-form></div>\n<script src="${ORIGIN}/widget.js" data-button="false" async></script>`,
    own: `<a href="#" onclick="ReferralDesk.open(); return false;">${label}</a>\n<script src="${ORIGIN}/widget.js" data-button="false" async></script>`,
  }[style];
  return (
    <>
      <Step n="1" title="Choose how it looks">
        <div className="choice">
          {[["button", "Floating button", "Sits in the corner of every page"], ["inline", "Form on a page", "The full form, right on the page"],
            ["own", "Your own link", "Opens the form from a link you already have"]].map(([k, t, d]) => (
            <button key={k} className={style === k ? "on" : ""} onClick={() => setStyle(k)}><b>{t}</b><span>{d}</span></button>
          ))}
        </div>
        {style !== "inline" && (
          <label className="field"><span>Button text</span><input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={40} /></label>
        )}
        <div className="widget-preview">
          <span className="muted small">Preview</span>
          {style === "inline" ? <div className="preview-form"><b>Send a referral</b><i /><i /><i /><span className="preview-btn">Send referral</span></div>
            : style === "button" ? <span className="preview-fab">{label}</span> : <a href="#preview" onClick={(e) => e.preventDefault()}>{label}</a>}
        </div>
      </Step>
      <Step n="2" title="Copy this into the website">
        <CodeBox code={code} />
        <p className="muted small">Paste it just before <code>&lt;/body&gt;</code>, or into your site builder's custom code box. The colour follows your brand colour in Settings.</p>
      </Step>
      <Step n="3" title="Try it">
        <p>Send yourself a test referral. It appears in your inbox within seconds.</p>
        <a className="btn btn-small" href="/widget-demo.html" target="_blank" rel="noreferrer">Open a sample clinic website</a>
      </Step>
    </>
  );
}

function LinkSetup({ org }) {
  const toast = useToast();
  const url = `${ORIGIN}/refer`;
  const body = `Hello,\n\nYou can now send referrals to ${org || "us"} online:\n${url}\n\nAttach letters or test results, and you'll get a tracking code to follow progress.\n\nThank you`;
  return (
    <>
      <Step n="1" title="Your referral form">
        <div className="copy-row"><code>{url}</code><button className="btn btn-small" onClick={() => copyText(url, toast)}>Copy link</button></div>
        <a className="btn btn-small btn-quiet" href="/refer" target="_blank" rel="noreferrer">Open it</a>
      </Step>
      <Step n="2" title="Send it to referring clinics">
        <p>Email the link to the practices that refer to you, or add it to your letters, fax cover sheets and email signature.</p>
        <a className="btn btn-small" href={`mailto:?subject=${encodeURIComponent(`Send referrals to ${org || "us"} online`)}&body=${encodeURIComponent(body)}`}>Write an email with the link</a>
      </Step>
      <Step n="3" title="What senders see">
        <p>They fill in the patient, the reason and any files, and get a tracking code to check progress at <code>{ORIGIN}/track</code>.
          If the patient is already on file and everything is clear, it becomes a referral straight away; otherwise it waits for you.</p>
      </Step>
    </>
  );
}

function PartnerSetup({ initial, reload, onChanged }) {
  const toast = useToast();
  const [p, setP] = useState(initial || null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [trusted, setTrusted] = useState(true);
  const [busy, setBusy] = useState(false);

  async function add(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const np = await api.createPartner({ name, contact_email: email || null, trusted });
      setP(np);
      reload();
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }
  async function patch(change, msg) {
    try { const np = await api.updatePartner(p.id, change); setP({ ...np, api_key: p.api_key }); toast(msg); reload(); } catch (err) { toast(err.message, "error"); }
  }
  async function rotate() {
    if (!window.confirm(`Issue a new key for ${p.name}? Their current key and addresses stop working straight away.`)) return;
    try { setP(await api.rotatePartnerKey(p.id)); reload(); } catch (err) { toast(err.message, "error"); }
  }
  async function test() {
    try {
      const res = await fetch("/api/partner/referrals", { method: "POST", headers: { "Content-Type": "application/json", "X-API-Key": p.api_key },
        body: JSON.stringify({ patient_first_name: "Maria", patient_last_name: "Gonzalez", specialty: "Dermatology", reason: "Test from setup: changing mole", external_id: "TEST-1" }) });
      const j = await res.json();
      if (!res.ok) throw new Error(j.detail || "Test failed");
      toast(`Test referral arrived (${j.inbox_status})`);
      onChanged(); reload();
    } catch (err) { toast(err.message, "error"); }
  }

  if (!p) {
    return (
      <form onSubmit={add}>
        <Step n="1" title="Who are you connecting?">
          <label className="field"><span>Practice or hospital name</span><input value={name} onChange={(e) => setName(e.target.value)} required minLength={2} autoFocus /></label>
          <label className="field"><span>Their contact email <small className="muted">optional</small></span><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label className="toggle"><input type="checkbox" checked={trusted} onChange={(e) => setTrusted(e.target.checked)} /> Trusted: clear requests from them become referrals automatically</label>
        </Step>
        <div className="setup-actions"><button className="btn btn-primary" disabled={busy || name.trim().length < 2}>{busy ? "Connecting…" : "Connect"}</button></div>
      </form>
    );
  }

  const base = `${ORIGIN}/api`;
  const rows = [
    ["Email", `${base}/inbound/email/${p.inbound_token}`, "Forward a referrals mailbox here (SendGrid or Mailgun inbound parse)."],
    ["Fax", `${base}/inbound/fax/${p.inbound_token}`, "Set as the delivery address in a fax-to-email or fax-to-text service."],
    ["Voicemail", `${base}/inbound/voicemail/${p.inbound_token}`, "Set as the recording webhook on a phone line (Twilio). Calls are transcribed."],
    ["Text message", `${base}/inbound/sms/${p.inbound_token}`, "Set as the incoming-message webhook on an SMS number."],
    ["Software or EHR", `${base}/partner/referrals`, "Their developers send JSON or a FHIR ServiceRequest with the key."],
  ];
  return (
    <>
      <div className="partner-summary">
        <b>{p.name}</b>
        <span className={`state ${p.active ? (p.trusted ? "state-trusted" : "state-review") : "state-dismissed"}`}>{!p.active ? "Off" : p.trusted ? "Trusted" : "Always reviewed"}</span>
        <span className="muted small">{p.submissions || 0} sent</span>
      </div>
      {p.api_key && (
        <div className="key-once" role="alert">
          <p><b>Their software key.</b> Copy it now: it's shown only once.</p>
          <div className="copy-row"><code>{p.api_key}</code><button className="btn btn-small" onClick={() => copyText(p.api_key, toast)}>Copy</button></div>
          <button className="btn btn-small btn-quiet" onClick={test}>Send a test referral</button>
        </div>
      )}
      <Step n="1" title="Give them the ways they'll use">
        <p className="muted small">Each address is private to {p.name}. Share only the ones they need.</p>
        <dl className="endpoints">
          {rows.map(([label, url, how]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd><div className="copy-row"><code>{url}</code><button className="btn btn-small btn-quiet" onClick={() => copyText(url, toast)}>Copy</button></div>
                <span className="muted small">{how}</span></dd>
            </div>
          ))}
        </dl>
      </Step>
      <Step n="2" title="Manage">
        <div className="partner-actions">
          <button className="btn btn-small btn-quiet" onClick={() => patch({ trusted: !p.trusted }, p.trusted ? "Their requests will always wait for review" : "Clear requests now become referrals automatically")}>
            {p.trusted ? "Always review their requests" : "Trust them"}
          </button>
          <button className="btn btn-small btn-quiet" onClick={rotate}>New key and addresses</button>
          <button className="btn btn-small btn-quiet btn-danger" onClick={() => patch({ active: !p.active }, p.active ? `${p.name} switched off` : `${p.name} switched on`)}>
            {p.active ? "Switch off" : "Switch on"}
          </button>
        </div>
      </Step>
    </>
  );
}

function UploadSetup({ onChanged }) {
  const toast = useToast();
  const csv = useRef(null);
  const vm = useRef(null);
  const [busy, setBusy] = useState(false);
  async function run(fn, done) {
    setBusy(true);
    try { const r = await fn(); toast(done(r)); onChanged(); } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }
  return (
    <>
      <Step n="1" title="A spreadsheet of referrals">
        <p>Save it as CSV with a <code>body</code> column holding the referral text. <code>sender</code> and <code>subject</code> columns are optional.</p>
        <input ref={csv} type="file" accept=".csv" hidden onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) run(() => api.importCsv(f), (r) => `Imported ${r.imported}: ${r["Auto-created"] || 0} became referrals, ${r["Needs review"] || 0} to review`); }} />
        <button className="btn btn-small" disabled={busy} onClick={() => csv.current.click()}><Icon name="upload" size={16} /> Choose a CSV file</button>
      </Step>
      <Step n="2" title="A voicemail recording">
        <p>MP3, WAV, M4A or OGG. It's transcribed and read like any other request; the recording stays attached.</p>
        <input ref={vm} type="file" accept=".mp3,.wav,.m4a,.ogg,.webm,.amr,audio/*" hidden onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) run(() => api.uploadVoicemail(f), (r) => (r.body.includes("attached recording") ? "Voicemail added (it couldn't be transcribed)" : "Voicemail transcribed and added to the inbox")); }} />
        <button className="btn btn-small" disabled={busy} onClick={() => vm.current.click()}><Icon name="phone" size={16} /> Choose a recording</button>
      </Step>
    </>
  );
}
