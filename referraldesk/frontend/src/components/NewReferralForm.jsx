import React, { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { SPECIALTIES, fullName, useToast } from "../ui.jsx";

export default function NewReferralForm({ patients, onClose, onCreated, onPatientAdded }) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [patientId, setPatientId] = useState("");
  const [active, setActive] = useState(0);
  const [specialty, setSpecialty] = useState("");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [adding, setAdding] = useState(false);         // the "new patient" fields are open
  const [np, setNp] = useState({ first_name: "", last_name: "", date_of_birth: "", insurance_plan_id: "", address: "" });
  const [plans, setPlans] = useState([]);
  const [added, setAdded] = useState(null);            // a patient created here, not yet in the list
  const inputRef = useRef(null);

  useEffect(() => { api.insurancePlans().then(setPlans).catch(() => {}); }, []);

  function startAdding() {
    const parts = query.trim().split(/\s+/).filter(Boolean);
    setNp({ ...np, first_name: parts[0] || "", last_name: parts.slice(1).join(" ") });
    setAdding(true);
    setPatientId("");
  }

  async function addPatient() {
    setError(null);
    try {
      const p = await api.createPatient({ ...np, insurance_plan_id: np.insurance_plan_id || null, address: np.address || null });
      setAdded(p);
      setPatientId(p.id);
      setQuery(`${p.first_name} ${p.last_name}`);
      setAdding(false);
      toast(`${p.first_name} ${p.last_name} added as a patient`);
      onPatientAdded?.();
    } catch (err) { setError(err.message); }
  }

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const matches = useMemo(() => {
    const n = query.trim().toLowerCase();
    return patients.filter((p) => !n || fullName(p).toLowerCase().includes(n) || p.date_of_birth.includes(n)).slice(0, 6);
  }, [patients, query]);
  const patient = patients.find((p) => p.id === patientId) || (added && added.id === patientId ? added : null);

  function pick(p) {
    setPatientId(p.id);
    setQuery(fullName(p));
  }

  function onSearchKey(e) {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(matches.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter" && !patient && matches[active]) { e.preventDefault(); pick(matches[active]); }
    else if (e.key === "Enter" && !patient && !matches.length && query.trim()) { e.preventDefault(); startAdding(); }
  }

  async function submit(e) {
    e?.preventDefault();
    if (!patientId || !specialty) return;
    setSubmitting(true);
    setError(null);
    try {
      const r = await api.createReferral({ patient_id: patientId, specialty_requested: specialty, notes: notes || undefined });
      toast(`Referral created for ${fullName(patient)}. Matching has started.`);
      onCreated(r);
    } catch (err) {
      setError(err.message);
    } finally { setSubmitting(false); }
  }

  return (
    <div className="scrim" onClick={onClose}>
      <form className="dialog new-ref" role="dialog" aria-label="New referral" onClick={(e) => e.stopPropagation()}
        onSubmit={submit} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(e); }}>
        <h2>New referral</h2>

        <label className="field">
          <span>Patient</span>
          <input ref={inputRef} value={query} placeholder="Type a name or date of birth" autoComplete="off"
            onChange={(e) => { setQuery(e.target.value); setPatientId(""); setActive(0); setAdding(false); }} onKeyDown={onSearchKey}
            role="combobox" aria-expanded={!patient} aria-controls="patient-options" />
        </label>
        {!patient && !adding && (
          <ul className="options" id="patient-options" role="listbox">
            {matches.length === 0 && <li className="muted">No patient with that name yet.</li>}
            {matches.map((p, i) => (
              <li key={p.id} role="option" aria-selected={i === active} className={i === active ? "on" : ""}
                onMouseDown={(e) => { e.preventDefault(); pick(p); }}>
                <b>{fullName(p)}</b>
                <span className="muted">born {p.date_of_birth}{p.insurance_plan ? `, ${p.insurance_plan.name}` : ""}</span>
              </li>
            ))}
            <li className="add-new" onMouseDown={(e) => { e.preventDefault(); startAdding(); }}>
              <b>+ Add {query.trim() ? `\u201c${query.trim()}\u201d` : "someone"} as a new patient</b>
            </li>
          </ul>
        )}

        {adding && (
          <div className="new-patient-box">
            <div className="np-grid">
              <label className="field"><span>First name</span><input value={np.first_name} onChange={(e) => setNp({ ...np, first_name: e.target.value })} required /></label>
              <label className="field"><span>Last name</span><input value={np.last_name} onChange={(e) => setNp({ ...np, last_name: e.target.value })} required /></label>
              <label className="field"><span>Date of birth</span><input type="date" value={np.date_of_birth} onChange={(e) => setNp({ ...np, date_of_birth: e.target.value })} required /></label>
              <label className="field"><span>Insurance</span>
                <select value={np.insurance_plan_id} onChange={(e) => setNp({ ...np, insurance_plan_id: e.target.value })}>
                  <option value="">Not known yet</option>
                  {plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </label>
              <label className="field np-wide"><span>Address <small className="muted">optional, helps find nearby providers</small></span>
                <input value={np.address} onChange={(e) => setNp({ ...np, address: e.target.value })} placeholder="Street, city, state" />
              </label>
            </div>
            <div className="np-actions">
              <button type="button" className="btn btn-small btn-primary" disabled={!np.first_name.trim() || !np.last_name.trim() || !np.date_of_birth} onClick={addPatient}>Add patient</button>
              <button type="button" className="btn btn-small btn-quiet" onClick={() => setAdding(false)}>Cancel</button>
              {!np.insurance_plan_id && <span className="muted small">Without insurance, matching can't find an in-network provider yet.</span>}
            </div>
          </div>
        )}

        <fieldset className="field">
          <legend>Specialty</legend>
          <div className="segmented">
            {SPECIALTIES.map((s) => (
              <button type="button" key={s} className={specialty === s ? "on" : ""} onClick={() => setSpecialty(s)}>{s}</button>
            ))}
          </div>
        </fieldset>

        <label className="field">
          <span>Reason and notes <small className="muted">optional</small></span>
          <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Symptoms, urgency, anything the specialist should know" />
        </label>

        {error && <p className="text-late">{error}</p>}

        <div className="dialog-actions">
          <span className="muted small">Ctrl + Enter to create</span>
          <button type="button" className="btn btn-quiet" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={submitting || !patientId || !specialty}>
            {submitting ? "Creating…" : "Create referral"}
          </button>
        </div>
      </form>
    </div>
  );
}
