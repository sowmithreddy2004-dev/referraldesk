import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { applyBrand } from "../ui.jsx";

export default function TrackPage() {
  const initial = decodeURIComponent(window.location.pathname.split("/track/")[1] || "").trim();
  const [code, setCode] = useState(initial);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  async function look(c) {
    if (!c) return;
    setLoading(true);
    setError(null);
    try {
      setData(await api.track(c));
      window.history.replaceState(null, "", `/track/${encodeURIComponent(c)}`);
    } catch (e) {
      setData(null);
      setError(e.message);
    } finally { setLoading(false); }
  }

  useEffect(() => {
    document.title = "Referral status";
    api.intakeConfig().then((c) => applyBrand(c.brand_color)).catch(() => {});
    if (initial) look(initial);
  }, []); // eslint-disable-line

  return (
    <div className="public public-track">
      <div className="track-card">
        <div className="public-org">{data?.org_name || "Referral status"}</div>
        <h1>Check a referral</h1>
        <form className="track-form" onSubmit={(e) => { e.preventDefault(); look(code.trim()); }}>
          <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="Paste your tracking code" aria-label="Tracking code" />
          <button className="btn btn-primary" disabled={loading || !code.trim()}>{loading ? "Checking…" : "Check"}</button>
        </form>
        {error && <p className="form-error" role="alert">{error}. Check the code from your confirmation.</p>}

        {data && (
          <div className="track-result">
            <ol className="progress" aria-label="Progress">
              {data.steps.map((s, i) => (
                <li key={s} className={i < data.step ? "past" : i === data.step ? "now" : ""}>
                  <span className="pip" />{s}
                </li>
              ))}
            </ol>
            <h2>{data.status}</h2>
            <p>{data.detail}</p>
            <p className="muted small">Sent {new Date(data.submitted_at).toLocaleString()}</p>
          </div>
        )}
        <a className="track-link" href="/refer">Send a new referral</a>
      </div>
    </div>
  );
}
