import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { STATUSES, fullName, slaInfo, timeAgo, useToast } from "../ui.jsx";
import DraftDialog from "./DraftDialog.jsx";

export default function ReferralDetail({ referralId, onClose, onChanged }) {
  const toast = useToast();
  const [r, setR] = useState(null);
  const [match, setMatch] = useState(null);
  const [error, setError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [draft, setDraft] = useState(null);   // "referrer" | "patient"
  const [allHistory, setAllHistory] = useState(false);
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
    const onKey = (e) => { if (e.key === "Escape" && !document.querySelector(".dialog")) onClose(); };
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
              {r.status !== "Completed" && (
                <button className="btn btn-small btn-quiet rematch" onClick={async () => {
                  try { await api.rematch(r.id); toast("Finding a provider again"); await load(); onChanged(); } catch (e) { toast(e.message, "error"); }
                }}>Find a provider again</button>
              )}
            </section>

            <Preferences patient={r.patient} onSaved={async (rematch) => {
              if (rematch && r.status !== "Completed") { await api.rematch(r.id); toast("Preferences saved. Finding a provider again."); await load(); onChanged(); }
              else { toast("Preferences saved"); api.matchExplanation(referralId).then(setMatch).catch(() => {}); }
            }} />

            <section className="drawer-section">
              <h3>Keep people updated</h3>
              <div className="draft-buttons">
                <button className="btn btn-small" onClick={() => setDraft("referrer")}>Draft update to the referrer</button>
                <button className="btn btn-small" onClick={() => setDraft("patient")}>Draft update to the patient</button>
              </div>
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
                {[...r.events].reverse().slice(0, allHistory ? undefined : 3).map((ev) => (
                  <li key={ev.id}>
                    <b>{ev.event_type.replaceAll("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}</b>
                    {ev.detail && <p>{ev.detail}</p>}
                    <time className="muted">{new Date(ev.created_at).toLocaleString()}</time>
                  </li>
                ))}
              </ol>
              {r.events.length > 3 && (
                <button className="link-btn" onClick={() => setAllHistory(!allHistory)}>
                  {allHistory ? "Show less" : `Show all ${r.events.length} events`}
                </button>
              )}
            </section>
          </>
        )}
      </aside>
      {draft && (
        <div onClick={(e) => e.stopPropagation()}>
          <DraftDialog title={draft === "patient" ? "Update to the patient" : "Update to the referrer"} referralId={referralId}
            load={() => api.draftForReferral(referralId, draft)} onClose={() => setDraft(null)} />
        </div>
      )}
    </div>
  );
}

function Preferences({ patient, onSaved }) {
  const toast = useToast();
  const [p, setP] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { api.preferences(patient.id).then(setP).catch(() => {}); }, [patient.id]);
  if (!p) return null;
  const any = p.language || p.provider_gender || p.max_distance_km || p.telehealth_ok;
  async function save(e) {
    e.preventDefault();
    try {
      setP(await api.savePreferences(patient.id, { ...p, max_distance_km: p.max_distance_km ? Number(p.max_distance_km) : null,
        provider_gender: p.provider_gender || "" }));
      setOpen(false);
      onSaved(true);
    } catch (err) { toast(err.message, "error"); }
  }
  return (
    <section className="drawer-section">
      <h3>{patient.first_name}'s preferences</h3>
      {!open ? (
        <p>
          {any ? [p.language && `speaks ${p.language}`, p.provider_gender && `${p.provider_gender} provider`,
            p.max_distance_km && `within ${p.max_distance_km} km`, p.telehealth_ok && "telehealth is fine"].filter(Boolean).join(", ")
            : <span className="muted">None recorded. Matching uses availability, wait time and distance.</span>}
          {" "}<button className="btn btn-small btn-quiet" onClick={() => setOpen(true)}>{any ? "Change" : "Add"}</button>
        </p>
      ) : (
        <form className="prefs" onSubmit={save}>
          <label className="field"><span>Language</span><input value={p.language || ""} onChange={(e) => setP({ ...p, language: e.target.value })} placeholder="e.g. Spanish" /></label>
          <label className="field"><span>Provider gender</span>
            <select value={p.provider_gender || ""} onChange={(e) => setP({ ...p, provider_gender: e.target.value })}>
              <option value="">No preference</option><option value="female">Female</option><option value="male">Male</option>
            </select>
          </label>
          <label className="field"><span>Furthest they'll travel (km)</span><input type="number" min="1" value={p.max_distance_km || ""} onChange={(e) => setP({ ...p, max_distance_km: e.target.value })} /></label>
          <label className="toggle"><input type="checkbox" checked={p.telehealth_ok} onChange={(e) => setP({ ...p, telehealth_ok: e.target.checked })} /> Telehealth is fine</label>
          <div className="prefs-actions">
            <button className="btn btn-small btn-primary">Save and match again</button>
            <button type="button" className="btn btn-small btn-quiet" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}

function MatchExplanation({ match, chosen }) {
  const eligible = match.candidates.filter((c) => c.eligible);
  return (
    <details className="why" open={!chosen}>
      <summary>
        {eligible.length === 0
          ? `Why no match: no provider of this specialty can take this patient (network ${match.patient_network || "none"})`
          : `How providers were ranked: ${eligible.length} of ${match.candidates.length} can take this patient`}
      </summary>
      <table className="table table-compact">
        <thead><tr><th>Provider</th><th>Score</th><th>Why</th></tr></thead>
        <tbody>
          {match.candidates.map((c) => (
            <tr key={c.provider} className={c.provider === chosen ? "row-chosen" : c.eligible ? "" : "row-out"}>
              <td>{c.provider}{c.provider === chosen ? " (assigned)" : ""}<div className="muted small">{c.km} km{c.wait_days != null ? `, ${c.wait_days}-day wait` : ""}</div></td>
              <td>{c.score ?? "–"}</td>
              <td className="small">
                {c.eligible
                  ? <>availability {c.parts.availability}, wait {c.parts.wait}, distance {c.parts.distance}{c.parts.preferences ? `, preferences ${c.parts.preferences}` : ""}
                      {c.matched_preferences.length > 0 && <div className="text-ok">{c.matched_preferences.join(", ")}</div>}</>
                  : <span>Skipped: {c.excluded}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">Score out of 100: availability up to 30, wait time up to 30, distance up to 25, patient preferences up to 15.</p>
    </details>
  );
}
