import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { SOURCE_LABEL, useToast } from "../ui.jsx";

export default function Summary({ onOpen }) {
  const toast = useToast();
  const [days, setDays] = useState(1);
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try { setS(await api.summary(days)); } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }, [days, toast]);
  useEffect(() => { load(); }, [load]);

  if (!s) return <div className="page"><p className="muted">Putting the summary together…</p></div>;
  const rq = s.requests, rf = s.referrals;
  const sources = Object.entries(rq.by_source).sort((a, b) => b[1] - a[1]);
  const maxSource = Math.max(1, ...sources.map(([, n]) => n));

  return (
    <div className="page page-narrow">
      <header className="page-head">
        <div>
          <h1>Daily summary</h1>
          <p className="lede">What came in, what got done, and what needs you first.</p>
        </div>
        <div className="head-actions">
          <div className="segmented segmented-small" role="group" aria-label="Period">
            {[[1, "Today"], [7, "7 days"], [30, "30 days"]].map(([d, l]) => (
              <button key={d} className={days === d ? "on" : ""} onClick={() => setDays(d)}>{l}</button>
            ))}
          </div>
          <button className="btn btn-quiet btn-small" disabled={busy} onClick={load}>Refresh</button>
        </div>
      </header>

      <section className="channel summary-written">
        <p>{s.written}</p>
        <span className="muted small">
          {s.written_by === "claude" ? "Written by Claude from the figures below." : "Connect Claude in Settings for a written summary."}
          {s.email_enabled ? " Emailed to admins each morning." : ""}
        </span>
      </section>

      <div className="figures">
        <Figure n={rq.total} label="requests arrived" />
        <Figure n={rq.auto_created} label="became referrals on their own" />
        <Figure n={rq.waiting_for_review} label="waiting for review" tone={rq.waiting_for_review ? "warn" : ""} />
        <Figure n={rf.matched} label="got a provider" />
        <Figure n={rf.avg_hours_to_provider ?? "–"} label="hours on average to a provider" />
        <Figure n={rf.overdue} label="overdue now" tone={rf.overdue ? "bad" : ""} />
      </div>

      <div className="summary-grid">
        <section className="channel">
          <h2>Where requests came from</h2>
          {sources.length === 0 && <p className="muted">No requests in this period.</p>}
          <ul className="bars">
            {sources.map(([k, n]) => (
              <li key={k}>
                <span>{SOURCE_LABEL[k] || k}</span>
                <span className="bar"><i style={{ width: `${(n / maxSource) * 100}%` }} /></span>
                <b>{n}</b>
              </li>
            ))}
          </ul>
        </section>
        <section className="channel">
          <h2>Busiest senders</h2>
          {s.top_senders.length === 0 && <p className="muted">No requests in this period.</p>}
          <ol className="senders">
            {s.top_senders.map((x) => <li key={x.sender}><span>{x.sender}</span><b>{x.requests}</b></li>)}
          </ol>
        </section>
      </div>

      <section className="channel">
        <div className="channel-head">
          <h2>At risk of stalling</h2>
          <span className="channel-count">{s.at_risk_total} referral{s.at_risk_total === 1 ? "" : "s"}</span>
        </div>
        {s.at_risk.length === 0 ? <p className="muted">Nothing looks stuck right now.</p> : (
          <ul className="risk-list">
            {s.at_risk.map((r) => (
              <li key={r.referral_id}>
                <button onClick={() => onOpen(r.referral_id)}>
                  <span className={`risk-dot risk-${r.level}`} aria-label={r.level === "high" ? "High risk" : "Medium risk"} />
                  <b>{r.patient}</b>, {r.specialty} <span className="muted">({r.status})</span>
                  <span className="risk-why">{r.reasons.join("; ")}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Figure({ n, label, tone }) {
  return (
    <div className={`figure ${tone ? `figure-${tone}` : ""}`}>
      <b>{n}</b>
      <span>{label}</span>
    </div>
  );
}
