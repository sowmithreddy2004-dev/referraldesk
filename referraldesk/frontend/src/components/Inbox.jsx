import React, { useEffect, useState, useCallback, useRef } from "react";
import { api } from "../api.js";

const SPECIALTIES = ["Cardiology", "Dermatology", "Orthopedics", "Endocrinology"];
const SOURCE_LABEL = {
  fax: "Fax", email: "Email", portal: "Patient portal", phone: "Voicemail",
  ehr_fhir: "EHR (FHIR)", csv: "CSV import", chat: "Chat draft",
};

function timeAgo(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function InboxItem({ m, patients, onChanged }) {
  const [patientId, setPatientId] = useState(m.patient_id || "");
  const [specialty, setSpecialty] = useState(m.specialty || "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const pending = m.status === "Needs review";

  async function act(fn) {
    setBusy(true);
    setErr(null);
    try { await fn(); await onChanged(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }

  const pct = Math.round((m.confidence || 0) * 100);
  return (
    <div className={`inbox-item ${m.urgency === "Emergent" ? "emergent" : ""}`}>
      <div className="inbox-head">
        <span className={`src-badge src-${m.source}`}>{SOURCE_LABEL[m.source] || m.source}</span>
        <span className={`status-pill st-${m.status.replace(" ", "-").toLowerCase()}`}>{m.status}</span>
        {m.urgency && m.urgency !== "Routine" && (
          <span className={`urg urg-${m.urgency.toLowerCase()}`}>{m.urgency}</span>
        )}
        <span className="inbox-time">{timeAgo(m.received_at)}</span>
      </div>
      <div className="inbox-sender">{m.sender || "Unknown sender"}{m.subject ? ` · ${m.subject}` : ""}</div>
      <p className="inbox-body">{m.body}</p>

      <div className="inbox-read">
        <div className="read-label">What the system understood</div>
        <div className="read-grid">
          <span>Patient</span><b>{m.patient_name || "Not identified"}</b>
          <span>Specialty</span><b>{m.specialty || "Unclear"}</b>
          <span>Confidence</span>
          <b><span className="conf-bar"><i style={{ width: `${pct}%` }} /></span> {pct}% <small>({m.ai_mode === "claude" ? "Claude + rules" : m.ai_mode === "chat" ? "from chat" : "rules"})</small></b>
        </div>
        {m.flags.map((f) => <div key={f} className="flag">⚠ {f}</div>)}
        {m.missing.map((f) => <div key={f} className="flag soft">• Missing: {f}</div>)}
      </div>

      {pending && (
        <div className="inbox-actions">
          <select value={patientId} onChange={(e) => setPatientId(e.target.value)}>
            <option value="">Select patient…</option>
            {patients.map((p) => <option key={p.id} value={p.id}>{p.first_name} {p.last_name}</option>)}
          </select>
          <select value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
            <option value="">Select specialty…</option>
            {SPECIALTIES.map((s) => <option key={s}>{s}</option>)}
          </select>
          <button className="btn" disabled={busy || !patientId || !specialty}
            onClick={() => act(() => api.approveInbox(m.id, { patient_id: patientId, specialty }))}>
            Approve and create referral
          </button>
          <button className="btn secondary" disabled={busy} onClick={() => act(() => api.dismissInbox(m.id))}>
            Dismiss
          </button>
        </div>
      )}
      {m.referral_id && <div className="inbox-done">Referral created. It is on the board and being matched.</div>}
      {err && <div className="flag">{err}</div>}
    </div>
  );
}

export default function Inbox({ onReferralsChanged }) {
  const [items, setItems] = useState([]);
  const [patients, setPatients] = useState([]);
  const [filter, setFilter] = useState("Needs review");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);
  const fileRef = useRef(null);

  const load = useCallback(async () => {
    try { setItems(await api.listInbox()); } catch { /* shown by board banner */ }
  }, []);

  useEffect(() => {
    load();
    api.listPatients().then(setPatients).catch(() => {});
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);

  async function changed() { await load(); onReferralsChanged(); }

  async function simulate() {
    setBusy(true);
    try {
      const r = await api.simulateIntake(6);
      setNote(`${r.ingested} messages arrived from several channels: ${r.auto_created} became referrals automatically, ${r.needs_review} need your review.`);
      await changed();
    } finally { setBusy(false); }
  }

  async function onCsv(e) {
    const f = e.target.files[0];
    if (!f) return;
    setBusy(true);
    try {
      const r = await api.importCsv(f);
      setNote(`Imported ${r.imported} rows: ${r["Auto-created"] || 0} auto-created, ${r["Needs review"] || 0} need review.`);
      await changed();
    } catch (err) { setNote(err.message); } finally { setBusy(false); e.target.value = ""; }
  }

  const tabs = ["Needs review", "Auto-created", "Approved", "Dismissed", "All"];
  const count = (t) => (t === "All" ? items.length : items.filter((i) => i.status === t).length);
  const shown = filter === "All" ? items : items.filter((i) => i.status === filter);
  const bySource = items.reduce((a, i) => ({ ...a, [i.source]: (a[i.source] || 0) + 1 }), {});

  return (
    <div className="inbox-wrap">
      <div className="inbox-toolbar">
        <div>
          <h2>Intake inbox</h2>
          <div className="inbox-sub">
            Referral requests arrive from every channel. High-confidence ones become referrals automatically;
            anything unclear, urgent or duplicated waits for a coordinator.
          </div>
        </div>
        <div className="topbar-actions">
          <input ref={fileRef} type="file" accept=".csv" hidden onChange={onCsv} />
          <button className="btn secondary" disabled={busy} onClick={() => fileRef.current.click()}>Import CSV</button>
          <button className="btn" disabled={busy} onClick={simulate}>{busy ? "Working…" : "Simulate incoming messages"}</button>
        </div>
      </div>

      {Object.keys(bySource).length > 0 && (
        <div className="source-strip">
          {Object.entries(bySource).map(([s, n]) => (
            <span key={s} className={`src-badge src-${s}`}>{SOURCE_LABEL[s] || s}: {n}</span>
          ))}
        </div>
      )}
      {note && <div className="inbox-note">{note}</div>}

      <div className="inbox-tabs">
        {tabs.map((t) => (
          <button key={t} className={filter === t ? "on" : ""} onClick={() => setFilter(t)}>
            {t} <span>{count(t)}</span>
          </button>
        ))}
      </div>

      <div className="inbox-list">
        {shown.length === 0 && <div className="inbox-empty">Nothing here. Use “Simulate incoming messages” to see intake from several channels.</div>}
        {shown.map((m) => <InboxItem key={m.id + m.status} m={m} patients={patients} onChanged={changed} />)}
      </div>
    </div>
  );
}
