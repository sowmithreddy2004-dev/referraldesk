import React, { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { SPECIALTIES, STATUSES, fullName, slaInfo, timeAgo, useToast } from "../ui.jsx";

const COLUMN_HINT = {
  New: "Just created",
  Matching: "Looking for an in-network provider",
  Scheduled: "Provider assigned",
  Overdue: "Past the due time",
  Completed: "Finished",
};

export default function Referrals({ referrals, onOpen, onChanged }) {
  const toast = useToast();
  const [layout, setLayout] = useState(() => localStorageGet("rd.layout", "board"));
  const [q, setQ] = useState("");
  const [specialty, setSpecialty] = useState("");
  const [attention, setAttention] = useState(false);
  const [sort, setSort] = useState({ key: "due", dir: 1 });
  const [busy, setBusy] = useState(false);
  const [risks, setRisks] = useState({});
  const searchRef = useRef(null);

  // Which referrals are likely to stall, and why (refreshed with the board).
  useEffect(() => {
    api.atRisk().then((r) => setRisks(Object.fromEntries(r.referrals.map((x) => [x.referral_id, x])))).catch(() => {});
  }, [referrals]);

  useEffect(() => { localStorageSet("rd.layout", layout); }, [layout]);

  useEffect(() => {
    function onKey(e) {
      if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector(".scrim")) return;
      if (e.key === "b") setLayout("board");
      else if (e.key === "t") setLayout("table");
      else if (e.key === "/") { e.preventDefault(); searchRef.current?.focus(); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return referrals.filter((r) => {
      if (specialty && r.specialty_requested !== specialty) return false;
      if (attention) {
        const s = slaInfo(r);
        if (!(s.tone === "late" || s.tone === "soon" || r.status === "Overdue" || risks[r.id])) return false;
      }
      if (!needle) return true;
      return [fullName(r.patient), r.specialty_requested, r.matched_provider?.name, r.id, r.notes]
        .some((x) => x && x.toLowerCase().includes(needle));
    });
  }, [referrals, q, specialty, attention, risks]);

  const open = referrals.filter((r) => r.status !== "Completed");
  const overdue = referrals.filter((r) => r.status === "Overdue" || slaInfo(r).tone === "late").length;
  const soon = referrals.filter((r) => slaInfo(r).tone === "soon").length;

  async function burst() {
    setBusy(true);
    try {
      await api.simulateBurst(10);
      toast("10 referrals queued for matching");
      await onChanged();
    } catch (e) { toast(e.message, "error"); } finally { setBusy(false); }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Referrals</h1>
          <p className="lede">
            {open.length} open. {overdue > 0 ? <b className="text-late">{overdue} overdue</b> : "None overdue"}
            {soon > 0 ? <>, <b className="text-soon">{soon} due within a day</b></> : ""}
            {Object.keys(risks).length > 0 ? <>, <b className="text-soon">{Object.keys(risks).length} at risk of stalling</b></> : ""}.
          </p>
        </div>
        <div className="head-actions">
          <button className="btn btn-quiet" disabled={busy} onClick={burst}>Simulate 10 at once</button>
        </div>
      </header>

      <div className="toolbar">
        <input ref={searchRef} className="search" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Search patient, provider, notes" aria-label="Search referrals"
          onKeyDown={(e) => { if (e.key === "Escape") { setQ(""); e.target.blur(); } }} />
        <select value={specialty} onChange={(e) => setSpecialty(e.target.value)} aria-label="Specialty">
          <option value="">All specialties</option>
          {SPECIALTIES.map((s) => <option key={s}>{s}</option>)}
        </select>
        <label className="toggle">
          <input type="checkbox" checked={attention} onChange={(e) => setAttention(e.target.checked)} />
          Only at risk, late or due soon
        </label>
        <div className="segmented segmented-small" role="group" aria-label="Layout">
          <button className={layout === "board" ? "on" : ""} onClick={() => setLayout("board")}>Board</button>
          <button className={layout === "table" ? "on" : ""} onClick={() => setLayout("table")}>Table</button>
        </div>
      </div>

      {layout === "board"
        ? <Board referrals={filtered} onOpen={onOpen} risks={risks} />
        : <Table referrals={filtered} onOpen={onOpen} sort={sort} setSort={setSort} risks={risks} />}
    </div>
  );
}

function Board({ referrals, onOpen, risks }) {
  return (
    <div className="board">
      {STATUSES.map((st) => {
        let items = referrals.filter((r) => r.status === st);
        const total = items.length;
        if (st === "Completed") items = items.slice(0, 12);
        return (
          <section key={st} className={`column col-${st.toLowerCase()}`} aria-label={st}>
            <header>
              <h2>{st}</h2>
              <span className="col-count">{total}</span>
              <p>{COLUMN_HINT[st]}</p>
            </header>
            <div className="column-body">
              {items.length === 0 && <div className="column-empty">None</div>}
              {items.map((r) => <Card key={r.id} r={r} onOpen={onOpen} risk={risks[r.id]} />)}
              {st === "Completed" && total > items.length && <div className="column-empty">{total - items.length} more in table view</div>}
            </div>
          </section>
        );
      })}
    </div>
  );
}

function Card({ r, onOpen, risk }) {
  const sla = slaInfo(r);
  return (
    <button className={`card sla-${sla.tone}`} onClick={() => onOpen(r.id)}>
      <div className="card-top">
        <b>{fullName(r.patient)}</b>
        {(sla.tone === "soon" || sla.tone === "late" || (sla.tone === "ok" && r.sla_due_at)) && (
          <span className={`sla sla-chip-${sla.tone}`}>{sla.label}</span>
        )}
      </div>
      <div className="card-spec">{r.specialty_requested}</div>
      <div className="card-prov">
        {r.matched_provider ? r.matched_provider.name : r.status === "Matching" ? "Finding a provider" : "No provider yet"}
      </div>
      {risk && <div className={`card-risk risk-text-${risk.level}`} title={risk.reasons.join("; ")}>{risk.reasons[0]}</div>}
    </button>
  );
}

const COLS = [
  { key: "patient", label: "Patient", val: (r) => fullName(r.patient) },
  { key: "specialty", label: "Specialty", val: (r) => r.specialty_requested },
  { key: "status", label: "Status", val: (r) => STATUSES.indexOf(r.status) },
  { key: "provider", label: "Provider", val: (r) => r.matched_provider?.name || "" },
  { key: "due", label: "Due", val: (r) => (r.status === "Completed" || r.status === "Scheduled" ? 9e15 : r.sla_due_at ? new Date(r.sla_due_at).getTime() : 8e15) },
  { key: "created", label: "Created", val: (r) => -new Date(r.created_at).getTime() },
];

function Table({ referrals, onOpen, sort, setSort, risks }) {
  const col = COLS.find((c) => c.key === sort.key);
  const rows = [...referrals].sort((a, b) => {
    const x = col.val(a), y = col.val(b);
    return (x > y ? 1 : x < y ? -1 : 0) * sort.dir;
  });
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {COLS.map((c) => (
              <th key={c.key} aria-sort={sort.key === c.key ? (sort.dir > 0 ? "ascending" : "descending") : "none"}>
                <button onClick={() => setSort((s) => ({ key: c.key, dir: s.key === c.key ? -s.dir : 1 }))}>
                  {c.label}{sort.key === c.key ? (sort.dir > 0 ? " ▲" : " ▼") : ""}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={COLS.length} className="empty">No referrals match these filters.</td></tr>}
          {rows.map((r) => {
            const sla = slaInfo(r);
            return (
              <tr key={r.id} tabIndex={0} onClick={() => onOpen(r.id)} onKeyDown={(e) => e.key === "Enter" && onOpen(r.id)}>
                <td><b>{fullName(r.patient)}</b>{risks[r.id] && <div className={`card-risk risk-text-${risks[r.id].level}`}>{risks[r.id].reasons[0]}</div>}</td>
                <td>{r.specialty_requested}</td>
                <td><span className={`status status-${r.status.toLowerCase()}`}>{r.status}</span></td>
                <td>{r.matched_provider?.name || <span className="muted">None yet</span>}</td>
                <td>{sla.tone === "done" || !r.sla_due_at ? <span className="muted">–</span> : <span className={`sla sla-chip-${sla.tone}`}>{sla.label}</span>}</td>
                <td className="muted">{timeAgo(r.created_at)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function localStorageGet(k, d) {
  try { return window.localStorage.getItem(k) || d; } catch { return d; }
}
function localStorageSet(k, v) {
  try { window.localStorage.setItem(k, v); } catch { /* storage unavailable */ }
}
