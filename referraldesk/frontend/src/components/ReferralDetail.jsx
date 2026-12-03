import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { STATUSES, fullName, slaInfo, timeAgo, useToast } from "../ui.jsx";

export default function ReferralDetail({ referralId, onClose, onChanged }) {
  const toast = useToast();
  const [r, setR] = useState(null);
  const [match, setMatch] = useState(null);
  const [error, setError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const closeRef = useRef(null);

  const load = useCallback(async () => {
    try {
      setR(await api.getReferral(referralId));
      api.matchExplanation(referralId).then(setMatch).catch(() => setMatch(null));
    } catch (e) { setError(e.message); }
  }, [referralId]);

  useEffect(() => { load(); }, [load]);
  // Matching runs in the background: refresh while it is still looking.
  useEffect(() => {
    if (!r || r.matched_provider || !["New", "Matching"].includes(r.status)) return;
    if (match && !match.candidates.some((c) => c.in_network)) return; // nothing can match; stop asking
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [r, match, load]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function setStatus(s) {
    try {
      await api.updateStatus(referralId, s);
      toast(`Marked ${s.toLowerCase()}`);
      await load();
      onChanged();
    } catch (e) { toast(e.message, "error"); }
  }

  async function upload(e) {
    const f = e.target.files[0];
    if (!f) return;
    setUploading(true);
    try {
      await api.uploadDocument(referralId, f);
      toast(`Attached ${f.name}`);
      await load();
    } catch (err) { toast(err.message, "error"); } finally { setUploading(false); e.target.value = ""; }
  }

  const sla = r ? slaInfo(r) : null;

  return (
    <div className="scrim scrim-drawer" onClick={onClose}>
      <aside className="drawer" role="dialog" aria-label="Referral" onClick={(e) => e.stopPropagation()}>
        <button ref={closeRef} className="drawer-close" onClick={onClose} aria-label="Close">Close <kbd className="kbd">Esc</kbd></button>
        {error && <p className="text-late">{error}</p>}
        {!r && !error && <p className="muted">Loading…</p>}
        {r && (
          <>
            <header className="drawer-head">
              <h2>{fullName(r.patient)}</h2>
              <p>
                {r.specialty_requested} referral, created {timeAgo(r.created_at)}.{" "}
                <span className={`sla sla-chip-${sla.tone}`}>{sla.label}</span>
              </p>
              <p className="muted small">
                Born {r.patient.date_of_birth}
                {r.patient.insurance_plan ? `, ${r.patient.insurance_plan.name} (${r.patient.insurance_plan.network_id})` : ""}
              </p>
            </header>

            <section className="drawer-section">
              <h3>Status</h3>
              <div className="segmented status-picker">
                {STATUSES.map((s) => (
                  <button key={s} className={`${r.status === s ? "on" : ""} st-${s.toLowerCase()}`} onClick={() => r.status !== s && setStatus(s)}>{s}</button>
                ))}
              </div>
            </section>

            <section className="drawer-section">
              <h3>Provider</h3>
              {r.matched_provider
                ? <p><b>{r.matched_provider.name}</b>, {r.matched_provider.specialty}</p>
                : <p className="muted">{["New", "Matching"].includes(r.status) ? "Looking for an in-network provider…" : "No provider assigned."}</p>}
              {match && <MatchExplanation match={match} chosen={r.matched_provider?.name} />}
            </section>

            {r.notes && (
              <section className="drawer-section">
                <h3>Notes</h3>
                <p className="notes">{r.notes}</p>
              </section>
            )}

            <section className="drawer-section">
              <h3>Documents</h3>
              {r.documents.length === 0 && <p className="muted">None attached.</p>}
              <ul className="docs">
                {r.documents.map((d) => (
                  <li key={d.id}>
                    <a href={api.documentUrl(d.id)} target="_blank" rel="noreferrer">{d.file_name}</a>
                    <span className="muted">{new Date(d.uploaded_at).toLocaleDateString()}</span>
                  </li>
                ))}
              </ul>
              <label className="btn btn-quiet btn-small file-btn">
                {uploading ? "Uploading…" : "Attach a file"}
                <input type="file" hidden onChange={upload} disabled={uploading} />
              </label>
            </section>

            <section className="drawer-section">
              <h3>History</h3>
              <ol className="timeline">
                {[...r.events].reverse().map((ev) => (
                  <li key={ev.id}>
                    <b>{ev.event_type.replaceAll("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}</b>
                    {ev.detail && <p>{ev.detail}</p>}
                    <time className="muted">{new Date(ev.created_at).toLocaleString()}</time>
                  </li>
                ))}
              </ol>
            </section>
          </>
        )}
      </aside>
    </div>
  );
}

function MatchExplanation({ match, chosen }) {
  const eligible = match.candidates.filter((c) => c.in_network);
  return (
    <details className="why" open={!chosen}>
      <summary>
        {eligible.length === 0
          ? `Why no match: no provider of this specialty takes the patient's network (${match.patient_network || "none"})`
          : `Why this provider: ${eligible.length} of ${match.candidates.length} take the patient's network`}
      </summary>
      <table className="table table-compact">
        <thead><tr><th>Provider</th><th>Network</th><th>Availability</th><th>Score</th></tr></thead>
        <tbody>
          {match.candidates.map((c) => (
            <tr key={c.provider} className={c.provider === chosen ? "row-chosen" : c.in_network ? "" : "row-out"}>
              <td>{c.provider}{c.provider === chosen ? " (assigned)" : ""}</td>
              <td>{c.in_network ? "In network" : "Out of network"}</td>
              <td>{c.availability}/10</td>
              <td>{c.score ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
