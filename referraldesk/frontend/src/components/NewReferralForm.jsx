import React, { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { SPECIALTIES, fullName, useToast } from "../ui.jsx";

export default function NewReferralForm({ patients, onClose, onCreated }) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [patientId, setPatientId] = useState("");
  const [active, setActive] = useState(0);
  const [specialty, setSpecialty] = useState("");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const inputRef = useRef(null);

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
  const patient = patients.find((p) => p.id === patientId);

  function pick(p) {
    setPatientId(p.id);
    setQuery(fullName(p));
  }

  function onSearchKey(e) {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(matches.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter" && !patient && matches[active]) { e.preventDefault(); pick(matches[active]); }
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
            onChange={(e) => { setQuery(e.target.value); setPatientId(""); setActive(0); }} onKeyDown={onSearchKey}
            role="combobox" aria-expanded={!patient} aria-controls="patient-options" />
        </label>
        {!patient && (
          <ul className="options" id="patient-options" role="listbox">
            {matches.length === 0 && <li className="muted">No patient with that name. Check the spelling or add them in the EHR first.</li>}
            {matches.map((p, i) => (
              <li key={p.id} role="option" aria-selected={i === active} className={i === active ? "on" : ""}
                onMouseDown={(e) => { e.preventDefault(); pick(p); }}>
                <b>{fullName(p)}</b>
                <span className="muted">born {p.date_of_birth}{p.insurance_plan ? `, ${p.insurance_plan.name}` : ""}</span>
              </li>
            ))}
          </ul>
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
