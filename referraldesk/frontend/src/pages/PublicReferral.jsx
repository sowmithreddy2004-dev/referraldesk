import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { applyBrand, fileSize } from "../ui.jsx";

const EMPTY = {
  submitter_type: "clinic", submitter_name: "", submitter_org: "", submitter_email: "", submitter_phone: "",
  patient_first_name: "", patient_last_name: "", patient_dob: "", specialty: "", urgency: "Routine",
  reason: "", consent: false, website: "",
};

export default function PublicReferral() {
  const params = new URLSearchParams(window.location.search);
  const embed = params.has("embed");
  const site = params.get("site");
  const [cfg, setCfg] = useState(null);
  const [f, setF] = useState(EMPTY);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(null);
  const [files, setFiles] = useState([]);
  const [uploadNote, setUploadNote] = useState(null);

  // Inside the website widget: tell the host page how tall we are, so its frame fits.
  // Measure the content, not the document: the document is at least as tall as the frame and would never shrink.
  useEffect(() => {
    if (!embed || window.parent === window) return;
    const el = document.querySelector(".public");
    if (!el) return;
    const post = () => window.parent.postMessage({ type: "referraldesk:height", height: Math.ceil(el.getBoundingClientRect().height) }, "*");
    post();
    const ro = new ResizeObserver(post);
    ro.observe(el);
    return () => ro.disconnect();
  }, [embed, done]);

  useEffect(() => {
    if (done && embed && window.parent !== window) window.parent.postMessage({ type: "referraldesk:done", status: done.status }, "*");
  }, [done, embed]);

  useEffect(() => {
    document.title = "Send a referral";
    api.intakeConfig().then((c) => { setCfg(c); applyBrand(c.brand_color); }).catch(() => setCfg({ org_name: "Specialty referrals", specialties: [] }));
  }, []);

  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const patientSelf = f.submitter_type === "patient";

  async function submit(e) {
    e.preventDefault();
    setSending(true);
    setError(null);
    try {
      const payload = { ...f };
      for (const k of ["submitter_org", "submitter_email", "submitter_phone", "patient_dob", "specialty"]) if (!payload[k]) payload[k] = null;
      if (patientSelf) payload.submitter_org = null;
      if (site) payload.source_site = site;
      const res = await api.submitPublicReferral(payload);
      // Files go up one at a time after the request is saved; the tracking code authorises them.
      const failed = [];
      for (const file of files) {
        try { await api.uploadPublicAttachment(res.tracking_id, file); } catch (err) { failed.push(`${file.name}: ${err.message}`); }
      }
      setUploadNote(files.length ? { sent: files.length - failed.length, failed } : null);
      setDone(res);
      window.scrollTo(0, 0);
    } catch (err) {
      setError(err.message);
    } finally { setSending(false); }
  }

  if (done) {
    const link = `${window.location.origin}/track/${done.tracking_id}`;
    return (
      <div className={`public ${embed ? "public-embed" : ""}`}>
        <div className="public-done">
          <h1>{done.status === "Accepted" ? "Referral accepted" : "Referral sent"}</h1>
          <p>{done.message || "The referral team will review it shortly."}</p>
          <p>Keep this tracking code to check progress. It does not show any patient details.</p>
          {uploadNote && (
            <p className={uploadNote.failed.length ? "form-error" : "muted"}>
              {uploadNote.sent} file{uploadNote.sent === 1 ? "" : "s"} attached.
              {uploadNote.failed.length > 0 && ` Not attached: ${uploadNote.failed.join("; ")}`}
            </p>
          )}
          <div className="tracking-code">{done.tracking_id}</div>
          <div className="public-actions">
            <a className="btn btn-primary" href={link} target={embed ? "_blank" : undefined} rel="noreferrer">Track this referral</a>
            <button className="btn btn-quiet" onClick={() => { setDone(null); setFiles([]); setUploadNote(null); setF({ ...EMPTY, submitter_type: f.submitter_type, submitter_name: f.submitter_name, submitter_org: f.submitter_org, submitter_email: f.submitter_email, submitter_phone: f.submitter_phone }); }}>
              Send another referral
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`public ${embed ? "public-embed" : ""}`}>
      {embed && (
        <div className="embed-head">
          <h1>Send a referral{cfg?.org_name ? ` to ${cfg.org_name}` : ""}</h1>
          {cfg?.form_intro && <p className="muted">{cfg.form_intro}</p>}
          <p className="emergency">{cfg?.emergency_notice || "This form is not for emergencies. If this is a medical emergency, call 911."}</p>
        </div>
      )}
      {!embed && (
        <aside className="public-side">
          <div className="public-org">{cfg?.org_name || " "}</div>
          <h1>Send a referral</h1>
          <p>For referring clinicians, and for patients who want to see one of our specialists.</p>
          <ol className="next-steps">
            <li><b>We receive it.</b> You get a tracking code straight away.</li>
            <li><b>A coordinator reviews it,</b> usually within {cfg?.review_time || "one business day"}, and checks the patient's insurance network.</li>
            <li><b>We assign a specialist</b> and contact the patient to book.</li>
          </ol>
          <p className="emergency">{cfg?.emergency_notice || "This form is not for emergencies. If this is a medical emergency, call 911."}</p>
          {cfg?.contact_phone && <p className="contact-line">Questions? Call <a href={`tel:${cfg.contact_phone}`}>{cfg.contact_phone}</a></p>}
          <a className="track-link" href="/track">Already sent one? Check its status</a>
        </aside>
      )}

      <form className="public-form" onSubmit={submit} noValidate={false}>
        <fieldset className="who">
          <legend>Who is sending this?</legend>
          <div className="segmented segmented-wide">
            <button type="button" className={!patientSelf ? "on" : ""} onClick={() => setF((x) => ({ ...x, submitter_type: "clinic" }))}>I'm referring a patient</button>
            <button type="button" className={patientSelf ? "on" : ""} onClick={() => setF((x) => ({ ...x, submitter_type: "patient" }))}>I'm the patient</button>
          </div>
        </fieldset>

        {!patientSelf && (
          <fieldset>
            <legend>Your details</legend>
            <div className="grid-2">
              <label className="field"><span>Your name</span><input required minLength={2} value={f.submitter_name} onChange={set("submitter_name")} autoComplete="name" /></label>
              <label className="field"><span>Practice or hospital</span><input value={f.submitter_org} onChange={set("submitter_org")} autoComplete="organization" /></label>
              <label className="field"><span>Email</span><input type="email" value={f.submitter_email} onChange={set("submitter_email")} autoComplete="email" /></label>
              <label className="field"><span>Phone</span><input type="tel" value={f.submitter_phone} onChange={set("submitter_phone")} autoComplete="tel" /></label>
            </div>
            <p className="hint">Give an email or a phone number so we can reach you with questions.</p>
          </fieldset>
        )}

        <fieldset>
          <legend>{patientSelf ? "About you" : "Patient"}</legend>
          <div className="grid-3">
            <label className="field"><span>First name</span><input required value={f.patient_first_name} onChange={set("patient_first_name")} autoComplete={patientSelf ? "given-name" : "off"} /></label>
            <label className="field"><span>Last name</span><input required value={f.patient_last_name} onChange={set("patient_last_name")} autoComplete={patientSelf ? "family-name" : "off"} /></label>
            <label className="field"><span>Date of birth</span><input type="date" value={f.patient_dob} onChange={set("patient_dob")} /></label>
          </div>
          {patientSelf && (
            <div className="grid-2">
              <label className="field"><span>Your name as it should appear</span><input required minLength={2} value={f.submitter_name} onChange={set("submitter_name")} autoComplete="name" /></label>
              <span />
              <label className="field"><span>Email</span><input type="email" value={f.submitter_email} onChange={set("submitter_email")} autoComplete="email" /></label>
              <label className="field"><span>Phone</span><input type="tel" value={f.submitter_phone} onChange={set("submitter_phone")} autoComplete="tel" /></label>
            </div>
          )}
        </fieldset>

        <fieldset>
          <legend>What is needed</legend>
          <label className="field">
            <span>Specialty</span>
            <select value={f.specialty} onChange={set("specialty")}>
              <option value="">Not sure, please decide</option>
              {(cfg?.specialties || []).map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Reason for referral</span>
            <textarea required minLength={5} rows={5} value={f.reason} onChange={set("reason")}
              placeholder={patientSelf ? "What's going on, how long it has lasted, and who your regular doctor is" : "Symptoms, relevant history, tests done, and what you'd like the specialist to do"} />
          </label>
          <fieldset className="field">
            <legend>How soon</legend>
            <div className="segmented">
              <button type="button" className={f.urgency === "Routine" ? "on" : ""} onClick={() => setF((x) => ({ ...x, urgency: "Routine" }))}>Routine</button>
              <button type="button" className={f.urgency === "Urgent" ? "on u-urgent" : "u-urgent"} onClick={() => setF((x) => ({ ...x, urgency: "Urgent" }))}>Within a few days</button>
            </div>
          </fieldset>
        </fieldset>

        <fieldset>
          <legend>Files <span className="legend-note">optional</span></legend>
          <label className="dropzone">
            <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.heic,.gif,.doc,.docx,.txt,.rtf,.tif,.tiff"
              onChange={(e) => {
                const max = cfg?.max_files || 5, mb = cfg?.max_file_mb || 10;
                const picked = [...files, ...e.target.files].slice(0, max);
                const tooBig = picked.filter((x) => x.size > mb * 1048576);
                if (tooBig.length) setError(`${tooBig.map((x) => x.name).join(", ")} ${tooBig.length > 1 ? "are" : "is"} over ${mb} MB`);
                setFiles(picked.filter((x) => x.size <= mb * 1048576));
                e.target.value = "";
              }} />
            <span><b>Add a referral letter, test results or images</b><br />
              <span className="muted">PDF, photos, Word or text. Up to {cfg?.max_files || 5} files, {cfg?.max_file_mb || 10} MB each.</span></span>
          </label>
          {files.length > 0 && (
            <ul className="picked">
              {files.map((x, i) => (
                <li key={i}><span>{x.name}</span><span className="muted small">{fileSize(x.size)}</span>
                  <button type="button" className="btn btn-small btn-quiet" onClick={() => setFiles(files.filter((_, j) => j !== i))}>Remove</button></li>
              ))}
            </ul>
          )}
        </fieldset>

        {/* Honeypot: hidden from people, filled by bots */}
        <label className="hp" aria-hidden="true">Website<input tabIndex={-1} autoComplete="off" value={f.website} onChange={set("website")} /></label>

        <label className="consent">
          <input type="checkbox" required checked={f.consent} onChange={set("consent")} />
          <span>{patientSelf ? "I agree to share this information with the referral team." : "The patient has agreed to this referral and to sharing this information."}</span>
        </label>

        {error && <p className="form-error" role="alert">{error}</p>}

        <button className="btn btn-primary btn-large" disabled={sending}>{sending ? (files.length ? "Sending files…" : "Sending…") : "Send referral"}</button>
      </form>
    </div>
  );
}
