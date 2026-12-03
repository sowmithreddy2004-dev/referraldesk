import React, { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import DraftDialog from "./DraftDialog.jsx";
import {
  Highlighted, Kbd, SOURCE_LABEL, SPECIALTIES, SourceTag, UrgencyTag, fileSize, fullName, timeAgo, useToast,
} from "../ui.jsx";

const TABS = [
  { key: "review", label: "To review", match: (m) => m.status === "Needs review" },
  { key: "done", label: "Handled", match: (m) => m.status === "Auto-created" || m.status === "Approved" },
  { key: "dismissed", label: "Dismissed", match: (m) => m.status === "Dismissed" },
  { key: "all", label: "All", match: () => true },
];
const URG_RANK = { Emergent: 0, Urgent: 1, Routine: 2 };

const isReady = (m) => m.status === "Needs review" && m.patient_id && m.specialty && m.urgency !== "Emergent" && !m.duplicate_of;

let plansCache = null;

export default function Inbox({ items, patients, onChanged, onOpenReferral, onPatientsChanged }) {
  const toast = useToast();
  const [tab, setTab] = useState("review");
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [checked, setChecked] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const searchRef = useRef(null);
  const fileRef = useRef(null);
  const vmRef = useRef(null);
  const listRef = useRef(null);

  const shown = useMemo(() => {
    const t = TABS.find((x) => x.key === tab);
    const needle = q.trim().toLowerCase();
    return items
      .filter(t.match)
      .filter((m) => !source || m.source === source)
      .filter((m) => !needle || [m.body, m.sender, m.subject, m.patient_name, m.specialty, m.submitter?.org]
        .some((x) => x && x.toLowerCase().includes(needle)))
      .sort((a, b) => (tab === "review" ? (URG_RANK[a.urgency] ?? 2) - (URG_RANK[b.urgency] ?? 2) : 0)
        || new Date(b.received_at) - new Date(a.received_at));
  }, [items, tab, source, q]);

  // Keep a valid selection: stay on the same item, else the first in the list.
  useEffect(() => {
    if (!shown.some((m) => m.id === selectedId)) setSelectedId(shown[0]?.id ?? null);
  }, [shown, selectedId]);

  const selected = shown.find((m) => m.id === selectedId) || null;
  const idx = shown.findIndex((m) => m.id === selectedId);
  const ready = shown.filter(isReady);
  const sources = [...new Set(items.map((m) => m.source))];

  function move(delta) {
    const next = shown[Math.min(shown.length - 1, Math.max(0, idx + delta))];
    if (next) {
      setSelectedId(next.id);
      listRef.current?.querySelector(`[data-id="${next.id}"]`)?.scrollIntoView({ block: "nearest" });
    }
  }

  function afterHandled(id) {
    // Jump to the next item so the coordinator never has to click back into the queue.
    const rest = shown.filter((m) => m.id !== id);
    const next = rest[Math.min(idx, rest.length - 1)];
    setSelectedId(next?.id ?? null);
  }

  async function approve(m, overrides) {
    setBusy(true);
    try {
      const r = await api.approveInbox(m.id, overrides);
      afterHandled(m.id);
      toast(`Referral created for ${r.patient_name}`, "ok", { label: "Open", run: () => onOpenReferral(r.referral_id) });
      await onChanged();
    } catch (e) {
      toast(e.message, "error");
    } finally { setBusy(false); }
  }

  async function dismiss(m) {
    setBusy(true);
    try {
      await api.dismissInbox(m.id);
      afterHandled(m.id);
      toast("Request dismissed");
      await onChanged();
    } catch (e) {
      toast(e.message, "error");
    } finally { setBusy(false); }
  }

  async function approveChecked() {
    const targets = shown.filter((m) => checked.has(m.id) && isReady(m));
    if (!targets.length) return;
    setBusy(true);
    let ok = 0;
    for (const m of targets) {
      try { await api.approveInbox(m.id, {}); ok++; } catch { /* reported below */ }
    }
    setChecked(new Set());
    toast(`${ok} referral${ok === 1 ? "" : "s"} created${ok < targets.length ? `, ${targets.length - ok} failed` : ""}`, ok < targets.length ? "warn" : "ok");
    await onChanged();
    setBusy(false);
  }

  async function simulate() {
    setBusy(true);
    try {
      const r = await api.simulateIntake(6);
      toast(`${r.ingested} requests arrived: ${r.auto_created} became referrals, ${r.needs_review} need review`);
      await onChanged();
    } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }

  async function onVoicemail(e) {
    const f = e.target.files[0];
    if (!f) return;
    setBusy(true);
    try {
      const r = await api.uploadVoicemail(f);
      toast(r.body.includes("listen to the attached recording") ? "Voicemail added. It couldn't be transcribed, so listen to it in the request."
        : `Voicemail transcribed${r.patient_name ? ` (${r.patient_name})` : ""}`);
      await onChanged();
      setSelectedId(r.id);
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); e.target.value = ""; }
  }

  async function onCsv(e) {
    const f = e.target.files[0];
    if (!f) return;
    setBusy(true);
    try {
      const r = await api.importCsv(f);
      toast(`Imported ${r.imported} rows: ${r["Auto-created"] || 0} became referrals, ${r["Needs review"] || 0} need review`);
      await onChanged();
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); e.target.value = ""; }
  }

  // j/k/x and / here; a and d live in the review pane, which knows the edited values.
  useEffect(() => {
    function onKey(e) {
      if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector(".scrim")) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); move(1); }
      else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); move(-1); }
      else if (e.key === "/") { e.preventDefault(); searchRef.current?.focus(); }
      else if (e.key === "x" && selected) toggle(selected.id);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function toggle(id) {
    setChecked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }

  const reviewCount = items.filter((m) => m.status === "Needs review").length;
  const checkedReady = shown.filter((m) => checked.has(m.id) && isReady(m)).length;

  return (
    <div className="page page-inbox">
      <header className="page-head">
        <div>
          <h1>Inbox</h1>
          <p className="lede">
            {reviewCount === 0 ? "Nothing waiting. New requests from every channel land here."
              : `${reviewCount} request${reviewCount === 1 ? "" : "s"} waiting for you. Confident ones were turned into referrals on their own.`}
          </p>
        </div>
        <div className="head-actions">
          <input ref={fileRef} type="file" accept=".csv" hidden onChange={onCsv} />
          <input ref={vmRef} type="file" accept=".mp3,.wav,.m4a,.ogg,.webm,.amr,audio/*" hidden onChange={onVoicemail} />
          <button className="btn btn-quiet" disabled={busy} onClick={() => vmRef.current.click()}>Add a voicemail</button>
          <button className="btn btn-quiet" disabled={busy} onClick={() => fileRef.current.click()}>Import CSV</button>
          <button className="btn btn-quiet" disabled={busy} onClick={simulate}>Simulate incoming requests</button>
        </div>
      </header>

      <div className="split">
        <section className="queue" aria-label="Requests">
          <div className="queue-tools">
            <div className="tabs" role="tablist">
              {TABS.map((t) => (
                <button key={t.key} role="tab" aria-selected={tab === t.key} className={tab === t.key ? "on" : ""} onClick={() => setTab(t.key)}>
                  {t.label} <span>{items.filter(t.match).length}</span>
                </button>
              ))}
            </div>
            <div className="queue-filters">
              <input ref={searchRef} className="search" value={q} onChange={(e) => setQ(e.target.value)}
                placeholder="Search" aria-label="Search the inbox"
                onKeyDown={(e) => { if (e.key === "Escape") { setQ(""); e.target.blur(); } }} />
              <select value={source} onChange={(e) => setSource(e.target.value)} aria-label="Filter by channel">
                <option value="">All channels</option>
                {sources.map((s) => <option key={s} value={s}>{SOURCE_LABEL[s] || s}</option>)}
              </select>
            </div>
            {tab === "review" && ready.length > 0 && (
              <div className="bulk">
                <label>
                  <input type="checkbox" checked={checkedReady === ready.length}
                    onChange={(e) => setChecked(e.target.checked ? new Set(ready.map((m) => m.id)) : new Set())} />
                  {ready.length} ready to approve: patient and specialty known
                </label>
                <button className="btn btn-small" disabled={busy || !checkedReady} onClick={approveChecked}>
                  Approve {checkedReady || ""}
                </button>
              </div>
            )}
          </div>

          <ul className="queue-list" ref={listRef}>
            {shown.length === 0 && (
              <li className="empty">
                {tab === "review" ? "You're caught up. New requests will appear here as they arrive." : "No requests match these filters."}
              </li>
            )}
            {shown.map((m) => (
              <li key={m.id} data-id={m.id}
                className={`row ${m.id === selectedId ? "row-on" : ""} rail-${(m.urgency || "Routine").toLowerCase()}`}
                onClick={() => setSelectedId(m.id)}>
                {m.status === "Needs review" && (
                  <input type="checkbox" className="row-check" aria-label="Select" checked={checked.has(m.id)}
                    disabled={!isReady(m)} title={isReady(m) ? "Select for bulk approval" : "Fill in patient and specialty first"}
                    onClick={(e) => e.stopPropagation()} onChange={() => toggle(m.id)} />
                )}
                <div className="row-main">
                  <div className="row-top">
                    <b>{m.patient_name || (m.submitter?.patient ? `${m.submitter.patient.first_name} ${m.submitter.patient.last_name} (not on file)` : "Patient unknown")}</b>
                    <span className="row-time">{timeAgo(m.received_at)}</span>
                  </div>
                  <div className="row-mid">
                    {m.specialty || "Specialty unclear"}
                    <UrgencyTag urgency={m.urgency} />
                  </div>
                  <div className="row-sub">
                    <SourceTag source={m.source} />
                    <span className="row-sender">{m.submitter?.org || m.sender || "Unknown sender"}</span>
                    {m.attachments?.length > 0 && <span className="clip" title={`${m.attachments.length} file(s) attached`}>{m.attachments.length} file{m.attachments.length > 1 ? "s" : ""}</span>}
                    {m.status !== "Needs review" && <span className={`state state-${m.status.replace(" ", "-").toLowerCase()}`}>{m.status}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className="review" aria-label="Selected request">
          {selected ? (
            <Review key={selected.id} m={selected} patients={patients} busy={busy}
              onPatientAdded={async () => { await onPatientsChanged(); await onChanged(); }}
              onApprove={approve} onDismiss={dismiss} onOpenReferral={onOpenReferral}
              position={`${idx + 1} of ${shown.length}`} />
          ) : (
            <div className="review-empty">
              <p>Select a request to review it.</p>
              <p className="muted">Use <Kbd>J</Kbd> and <Kbd>K</Kbd> to move through the list.</p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

/** Live ICD-10-CM search (National Library of Medicine). The chosen code goes into the referral notes. */
function DiagnosisPicker({ value, onChange }) {
  const [q, setQ] = useState("");
  const [opts, setOpts] = useState([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (q.trim().length < 2 || value) { setOpts([]); return; }
    const t = setTimeout(() => api.icd10(q).then((r) => { setOpts(r.results); setOpen(true); }).catch(() => setOpts([])), 250);
    return () => clearTimeout(t);
  }, [q, value]);
  return (
    <div className="field dx">
      <span>Diagnosis code <small className="muted">optional, ICD-10</small></span>
      {value ? (
        <div className="dx-chosen"><b>{value}</b><button type="button" className="btn btn-small btn-quiet" onClick={() => { onChange(""); setQ(""); }}>Change</button></div>
      ) : (
        <>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a symptom or condition, e.g. palpitations"
            onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
          {open && opts.length > 0 && (
            <ul className="options dx-options">
              {opts.map((o) => (
                <li key={o.code} onMouseDown={(e) => { e.preventDefault(); onChange(`${o.code} ${o.name}`); }}>
                  <b>{o.code}</b><span>{o.name}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function NewPatient({ m, onAdded }) {
  const toast = useToast();
  const sp = m.submitter.patient;
  const [plans, setPlans] = useState(plansCache || []);
  const [plan, setPlan] = useState("");
  const [dob, setDob] = useState(sp.date_of_birth || "");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!plansCache) api.insurancePlans().then((p) => { plansCache = p; setPlans(p); }).catch(() => {});
  }, []);
  async function add() {
    setBusy(true);
    try {
      await api.createPatientFromInbox(m.id, { insurance_plan_id: plan || null, date_of_birth: dob || null });
      toast(`${sp.first_name} ${sp.last_name} added as a patient`);
      await onAdded();
    } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }
  return (
    <div className="new-patient">
      <p><b>{sp.first_name} {sp.last_name}</b> isn't on file. Check the list below first; if they're new, add them.</p>
      <div className="new-patient-row">
        <input type="date" value={dob} onChange={(e) => setDob(e.target.value)} aria-label="Date of birth" />
        <select value={plan} onChange={(e) => setPlan(e.target.value)} aria-label="Insurance plan">
          <option value="">Insurance unknown</option>
          {plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button className="btn btn-small" disabled={busy || !dob} onClick={add}>Add as new patient</button>
      </div>
    </div>
  );
}

function Review({ m, patients, busy, onApprove, onDismiss, onOpenReferral, onPatientAdded, position }) {
  const [drafting, setDrafting] = useState(false);
  const [patientId, setPatientId] = useState(m.patient_id || "");
  useEffect(() => { if (m.patient_id && !patientId) setPatientId(m.patient_id); }, [m.patient_id]); // eslint-disable-line
  const [specialty, setSpecialty] = useState(m.specialty || "");
  const [urgency, setUrgency] = useState(m.urgency || "Routine");
  const [diagnosis, setDiagnosis] = useState("");
  const pending = m.status === "Needs review";
  const canApprove = pending && patientId && specialty && !busy;
  const patient = patients.find((p) => p.id === patientId);
  const pct = Math.round((m.confidence || 0) * 100);

  useEffect(() => {
    function onKey(e) {
      if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector(".scrim")) return;
      if (e.key === "a" && canApprove) { e.preventDefault(); onApprove(m, { patient_id: patientId, specialty, urgency, diagnosis: diagnosis || null }); }
      else if (e.key === "d" && pending && !busy) { e.preventDefault(); onDismiss(m); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <article className="review-card">
      <header className="review-head">
        <div>
          <h2>{m.subject || "Referral request"}</h2>
          <div className="review-meta">
            <SourceTag source={m.source} />
            <span>{m.sender || "Unknown sender"}</span>
            <span className="muted">{new Date(m.received_at).toLocaleString()}</span>
          </div>
        </div>
        <span className="muted position">{position}</span>
      </header>

      {m.submitter && (m.submitter.email || m.submitter.phone || m.submitter.name) && (
        <div className="contact">
          <span className="muted">Sent by</span>
          <span>{[m.submitter.name, m.submitter.org].filter(Boolean).join(", ") || "Partner"}</span>
          {m.submitter.email && <a href={`mailto:${m.submitter.email}`}>{m.submitter.email}</a>}
          {m.submitter.phone && <a href={`tel:${m.submitter.phone}`}>{m.submitter.phone}</a>}
        </div>
      )}

      <div className="review-grid">
        <div className="original">
          <h3>Message as received</h3>
          <p className="original-text">
            <Highlighted text={m.body} patientName={m.patient_name} specialty={m.specialty} />
          </p>
          {m.attachments?.length > 0 && (
            <div className="files">
              <h3>Attached files</h3>
              <ul>
                {m.attachments.map((a) => (
                  <li key={a.id}>
                    <a href={api.attachmentUrl(m.id, a.id)} target="_blank" rel="noreferrer">{a.file_name}</a>
                    <span className="muted small">{fileSize(a.size_bytes)}{a.read_text ? ", read for triage" : ""}</span>
                    {/\.(mp3|wav|m4a|ogg|webm)$/i.test(a.file_name) && <audio controls preload="none" src={api.attachmentUrl(m.id, a.id)} />}
                    {a.text && (
                      <details className="read-text"><summary>What was read from it</summary><p>{a.text}</p></details>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="legend">
            <span><mark className="hl hl-pt">name</mark> patient</span>
            <span><mark className="hl hl-sp">words</mark> specialty</span>
            <span><mark className="hl hl-urg">words</mark> urgency</span>
          </div>
        </div>

        <div className="reading">
          <h3>What the system read</h3>
          <div className="confidence" title="How sure the triage step is">
            <div className="meter"><i style={{ width: `${pct}%` }} className={pct >= 85 ? "high" : pct >= 50 ? "mid" : "low"} /></div>
            <span>{pct}% sure{m.matched_by ? `, patient matched by ${m.matched_by}` : ""}</span>
          </div>

          {(m.flags.length > 0 || m.missing.length > 0) && (
            <ul className="flags">
              {m.flags.map((f) => <li key={f} className="flag-hard">{f}</li>)}
              {m.missing.map((f) => <li key={f} className="flag-soft">Missing: {f}</li>)}
            </ul>
          )}

          {pending && !patientId && m.submitter?.patient && <NewPatient m={m} onAdded={onPatientAdded} />}

          <label className="field">
            <span>Patient</span>
            <select value={patientId} disabled={!pending} onChange={(e) => setPatientId(e.target.value)}>
              <option value="">Choose a patient</option>
              {patients.map((p) => <option key={p.id} value={p.id}>{fullName(p)}, born {p.date_of_birth}</option>)}
            </select>
            {patient?.insurance_plan && <small className="muted">{patient.insurance_plan.name} ({patient.insurance_plan.network_id})</small>}
          </label>

          <fieldset className="field">
            <legend>Specialty</legend>
            <div className="segmented segmented-grid">
              {SPECIALTIES.map((s) => (
                <button key={s} type="button" disabled={!pending} className={specialty === s ? "on" : ""} onClick={() => setSpecialty(s)}>{s}</button>
              ))}
            </div>
          </fieldset>

          {pending && <DiagnosisPicker value={diagnosis} onChange={setDiagnosis} />}

          <fieldset className="field">
            <legend>Urgency</legend>
            <div className="segmented segmented-urgency">
              {["Routine", "Urgent", "Emergent"].map((u) => (
                <button key={u} type="button" disabled={!pending} className={`${urgency === u ? "on" : ""} u-${u.toLowerCase()}`} onClick={() => setUrgency(u)}>{u}</button>
              ))}
            </div>
          </fieldset>
        </div>
      </div>

      <footer className="review-actions">
        {pending ? (
          <>
            <button className="btn btn-primary" disabled={!canApprove}
              onClick={() => onApprove(m, { patient_id: patientId, specialty, urgency, diagnosis: diagnosis || null })}>
              Create referral <Kbd>A</Kbd>
            </button>
            <button className="btn btn-quiet" disabled={busy} onClick={() => onDismiss(m)}>Dismiss <Kbd>D</Kbd></button>
            {(m.missing.length > 0 || !patientId || !specialty) && (
              <button className="btn btn-quiet" onClick={() => setDrafting(true)}>Ask for missing details</button>
            )}
            {!canApprove && !busy && <span className="muted">Choose a patient and a specialty to create the referral.</span>}
          </>
        ) : m.referral_id ? (
          <>
            <span className="done-note">{m.status === "Auto-created" ? "Created automatically." : "Approved."} The referral is being matched to a provider.</span>
            <button className="btn btn-quiet" onClick={() => onOpenReferral(m.referral_id)}>Open referral</button>
          </>
        ) : (
          <span className="muted">Dismissed {m.handled_at ? timeAgo(m.handled_at) : ""}.</span>
        )}
      </footer>
      {drafting && <DraftDialog title="Ask the sender for missing details" load={() => api.draftForInbox(m.id)} onClose={() => setDrafting(false)} />}
    </article>
  );
}
