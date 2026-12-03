import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { copyText, useToast } from "../ui.jsx";

/** Shows a drafted email to check and edit, then copy, open in the user's email app, or send. */
export default function DraftDialog({ load, referralId, title, onClose }) {
  const toast = useToast();
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    load().then(setD).catch((e) => setError(e.message));
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []); // eslint-disable-line

  const mailto = d ? `mailto:${encodeURIComponent(d.to_email || "")}?subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}` : "#";

  async function send() {
    setBusy(true);
    try {
      await api.sendMessage({ to_email: d.to_email, subject: d.subject, body: d.body, referral_id: referralId || null });
      toast(`Sent to ${d.to_email}`);
      onClose();
    } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }

  return (
    <div className="scrim" onClick={onClose}>
      <div className="dialog draft" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <h2>{title}</h2>
        {error && <p className="text-late">{error}</p>}
        {!d && !error && <p className="muted">Writing the draft…</p>}
        {d && (
          <>
            <p className="muted small">
              {d.written_by === "claude" ? "Written by Claude from this referral's details." : "Written from a template."} Check it before sending.
            </p>
            <label className="field"><span>To</span>
              <input value={d.to_email || ""} onChange={(e) => setD({ ...d, to_email: e.target.value })} placeholder={d.to_name ? `${d.to_name}'s email` : "Email address"} />
            </label>
            <label className="field"><span>Subject</span><input value={d.subject} onChange={(e) => setD({ ...d, subject: e.target.value })} /></label>
            <label className="field"><span>Message</span><textarea rows={11} value={d.body} onChange={(e) => setD({ ...d, body: e.target.value })} /></label>
            <div className="dialog-actions">
              <button className="btn btn-quiet" onClick={() => copyText(`Subject: ${d.subject}\n\n${d.body}`, toast)}>Copy</button>
              <a className="btn btn-quiet" href={mailto}>Open in my email</a>
              {d.email_enabled
                ? <button className="btn btn-primary" disabled={busy || !d.to_email} onClick={send}>{busy ? "Sending…" : "Send"}</button>
                : <span className="muted small">Sending from here needs email set up on the server.</span>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
