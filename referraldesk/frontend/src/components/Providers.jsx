import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useToast } from "../ui.jsx";

export default function Providers() {
  const toast = useToast();
  const [dir, setDir] = useState(null);
  const [spec, setSpec] = useState("");

  const load = useCallback(() => api.providerDirectory().then(setDir).catch((e) => toast(e.message, "error")), [toast]);
  useEffect(() => { load(); }, [load]);
  if (!dir) return <div className="page"><p className="muted">Loading…</p></div>;

  const shown = dir.providers.filter((p) => !spec || p.specialty === spec);

  async function patch(p, change) {
    try { await api.updateProvider(p.id, change); load(); } catch (e) { toast(e.message, "error"); }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Providers</h1>
          <p className="lede">Specialists that referrals are matched to. Add real ones from the national NPI Registry, then set the networks they take,
            how soon they can see someone, and who they suit best. Matching uses all of it.</p>
        </div>
      </header>

      <NpiSearch networks={dir.networks} specialties={dir.specialties} onAdded={load} />

      <div className="toolbar">
        <select value={spec} onChange={(e) => setSpec(e.target.value)} aria-label="Specialty">
          <option value="">All specialties ({dir.providers.length})</option>
          {dir.specialties.map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      <div className="table-wrap">
        <table className="table table-static">
          <thead><tr><th>Provider</th><th>Specialty</th><th>Networks taken</th><th>Capacity</th><th>Fit</th><th>Active</th></tr></thead>
          <tbody>
            {shown.map((p) => (
              <tr key={p.id}>
                <td>
                  <b>{p.name}</b>
                  {p.npi && <div className="muted small">NPI {p.npi}{p.phone ? `, ${p.phone}` : ""}</div>}
                  {p.address && <div className="muted small">{p.address}</div>}
                </td>
                <td>{p.specialty}</td>
                <td>
                  <div className="net-picks">
                    {dir.networks.map(([id, name]) => (
                      <label key={id} title={name}>
                        <input type="checkbox" checked={p.network_ids.includes(id)}
                          onChange={(e) => patch(p, { network_ids: e.target.checked ? [...p.network_ids, id] : p.network_ids.filter((n) => n !== id) })} />
                        {id}
                      </label>
                    ))}
                  </div>
                  {p.network_ids.length === 0 && <div className="text-late small">Takes no network yet: can't be matched</div>}
                </td>
                <td className="cap">
                  <label>Availability
                    <select value={p.availability_score} onChange={(e) => patch(p, { availability_score: Number(e.target.value) })}>
                      {Array.from({ length: 11 }, (_, i) => <option key={i} value={i}>{i}/10</option>)}
                    </select>
                  </label>
                  <label>Wait (days)
                    <input type="number" min="0" max="365" defaultValue={p.wait_days ?? ""} placeholder="?"
                      onBlur={(e) => { const v = e.target.value; if (String(v) !== String(p.wait_days ?? "")) patch(p, v === "" ? { clear_wait: true } : { wait_days: Number(v) }); }} />
                  </label>
                  <label className="toggle"><input type="checkbox" checked={p.accepts_new} onChange={(e) => patch(p, { accepts_new: e.target.checked })} /> Taking new patients</label>
                </td>
                <td className="cap">
                  <label>Languages
                    <input defaultValue={p.languages || ""} placeholder="English, Spanish"
                      onBlur={(e) => { if (e.target.value !== (p.languages || "")) patch(p, { languages: e.target.value }); }} />
                  </label>
                  <label>Gender
                    <select value={p.gender || ""} onChange={(e) => patch(p, { gender: e.target.value })}>
                      <option value="">Not set</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option>
                    </select>
                  </label>
                  <label className="toggle"><input type="checkbox" checked={p.telehealth} onChange={(e) => patch(p, { telehealth: e.target.checked })} /> Telehealth</label>
                </td>
                <td>{p.active_referrals}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function NpiSearch({ networks, specialties, onAdded }) {
  const toast = useToast();
  const [q, setQ] = useState({ specialty: specialties[0], postal_code: "", city: "", state: "", name: "" });
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [nets, setNets] = useState(networks.map(([id]) => id));
  const set = (k) => (e) => setQ({ ...q, [k]: e.target.value });

  async function search(e) {
    e.preventDefault();
    setBusy(true);
    try {
      setRes(await api.npiSearch({ ...q, postal_code: q.postal_code || null, city: q.city || null, state: q.state || null, name: q.name || null }));
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  async function add(r) {
    try {
      const p = await api.importProvider({ npi: r.npi, specialty: q.specialty, network_ids: nets, availability_score: 5 });
      toast(`${p.name} added${p.located ? "" : " (address not found on the map; distance uses the city centre)"}`);
      setRes((x) => ({ ...x, results: x.results.map((y) => (y.npi === r.npi ? { ...y, in_directory: true } : y)) }));
      onAdded();
    } catch (err) { toast(err.message, "error"); }
  }

  return (
    <section className="channel npi">
      <div className="channel-head">
        <h2>Find real providers</h2>
        <span className="channel-count">Live from the NPPES NPI Registry (CMS)</span>
      </div>
      <form className="npi-form" onSubmit={search}>
        <select value={q.specialty} onChange={set("specialty")} aria-label="Specialty">{specialties.map((s) => <option key={s}>{s}</option>)}</select>
        <input value={q.postal_code} onChange={set("postal_code")} placeholder="ZIP code" aria-label="ZIP code" inputMode="numeric" />
        <span className="muted small">or</span>
        <input value={q.city} onChange={set("city")} placeholder="City" aria-label="City" />
        <input value={q.state} onChange={set("state")} placeholder="State" aria-label="State" maxLength={2} className="state-in" />
        <input value={q.name} onChange={set("name")} placeholder="Last name (optional)" aria-label="Last name" />
        <button className="btn btn-primary btn-small" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {res && (
        <>
          <div className="npi-nets">
            <span className="muted small">Add with networks:</span>
            {networks.map(([id, name]) => (
              <label key={id} className="toggle" title={name}>
                <input type="checkbox" checked={nets.includes(id)} onChange={(e) => setNets(e.target.checked ? [...nets, id] : nets.filter((n) => n !== id))} /> {id}
              </label>
            ))}
          </div>
          {res.count === 0 ? <p className="muted">No {q.specialty.toLowerCase()} providers found there. Try a nearby ZIP code or just the state.</p> : (
            <ul className="npi-results">
              {res.results.map((r) => (
                <li key={r.npi}>
                  <div>
                    <b>{r.name}</b>{r.credential ? `, ${r.credential}` : ""}
                    <div className="muted small">{r.taxonomy}</div>
                    <div className="muted small">{r.address}{r.phone ? `, ${r.phone}` : ""}, NPI {r.npi}</div>
                  </div>
                  {r.in_directory ? <span className="state state-approved">In your directory</span>
                    : <button className="btn btn-small" onClick={() => add(r)}>Add</button>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
