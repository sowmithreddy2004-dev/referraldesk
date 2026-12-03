import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { timeAgo, useToast } from "../ui.jsx";

export default function AccountDialog({ user, onClose, onSignOut, onHelp }) {
  const toast = useToast();
  const [users, setUsers] = useState([]);
  const [pw, setPw] = useState({ current: "", next: "" });
  const [nu, setNu] = useState({ name: "", email: "", password: "", role: "coordinator" });
  const [busy, setBusy] = useState(false);
  const admin = user.role === "admin";

  const load = () => api.listUsers().then(setUsers).catch(() => {});
  useEffect(() => {
    load();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function changePw(e) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.changePassword(pw.current, pw.next);
      setPw({ current: "", next: "" });
      toast("Password changed. Other browsers were signed out.");
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  async function addUser(e) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.addUser(nu);
      toast(`Added ${nu.name}. Share the password with them privately; they can change it after signing in.`);
      setNu({ name: "", email: "", password: "", role: "coordinator" });
      load();
    } catch (err) { toast(err.message, "error"); } finally { setBusy(false); }
  }

  async function toggle(u) {
    try {
      await api.updateUser(u.id, { active: !u.active });
      toast(u.active ? `${u.name} can no longer sign in` : `${u.name} can sign in again`);
      load();
    } catch (err) { toast(err.message, "error"); }
  }

  return (
    <div className="scrim" onClick={onClose}>
      <div className="dialog account" role="dialog" aria-label="Account" onClick={(e) => e.stopPropagation()}>
        <div className="account-head">
          <div>
            <h2>{user.name}</h2>
            <p className="muted">{user.email}, {user.role === "admin" ? "admin" : "coordinator"}</p>
          </div>
          <button className="btn btn-quiet" onClick={onSignOut}>Sign out</button>
        </div>

        <section>
          <h3>Change your password</h3>
          <form className="inline-form" onSubmit={changePw}>
            <input type="password" placeholder="Current password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} required autoComplete="current-password" aria-label="Current password" />
            <input type="password" placeholder="New password, 10+ characters" value={pw.next} minLength={10} onChange={(e) => setPw({ ...pw, next: e.target.value })} required autoComplete="new-password" aria-label="New password" />
            <button className="btn btn-small" disabled={busy}>Change</button>
          </form>
        </section>

        <section>
          <h3>Team</h3>
          <ul className="team">
            {users.map((u) => (
              <li key={u.id} className={u.active ? "" : "partner-off"}>
                <span><b>{u.name}</b> <span className="muted">{u.email}</span></span>
                <span className="muted small">{u.role}{u.last_login_at ? `, signed in ${timeAgo(u.last_login_at)}` : ", never signed in"}</span>
                {admin && u.id !== user.id && (
                  <button className="btn btn-small btn-quiet" onClick={() => toggle(u)}>{u.active ? "Switch off" : "Switch on"}</button>
                )}
              </li>
            ))}
          </ul>
          {admin && (
            <form className="add-user" onSubmit={addUser}>
              <input placeholder="Name" value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} required minLength={2} aria-label="Name" />
              <input type="email" placeholder="Email" value={nu.email} onChange={(e) => setNu({ ...nu, email: e.target.value })} required aria-label="Email" />
              <input type="text" placeholder="First password, 10+ characters" value={nu.password} minLength={10} onChange={(e) => setNu({ ...nu, password: e.target.value })} required autoComplete="off" aria-label="First password" />
              <select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })} aria-label="Role">
                <option value="coordinator">Coordinator</option>
                <option value="admin">Admin</option>
              </select>
              <button className="btn btn-small btn-primary" disabled={busy}>Add person</button>
            </form>
          )}
        </section>
        <div className="dialog-actions">
          {onHelp && <button className="btn btn-quiet" onClick={onHelp}>Keyboard shortcuts</button>}
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
