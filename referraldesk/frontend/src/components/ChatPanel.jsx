import React, { useState, useRef, useEffect } from "react";
import { api } from "../api.js";

const SUGGESTIONS = [
  "Give me a summary of the board",
  "Which referrals are overdue?",
  "Refer Daniel Okafor to endocrinology, urgent",
  "Why is Aisha's orthopedics referral stuck?",
];

export default function ChatPanel({ onChanged }) {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState([
    { role: "assistant", content: "Hi, I'm the ReferralDesk assistant. I can look up referrals, explain matching, and draft referrals for you to approve." },
  ]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState(null);
  const end = useRef(null);

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, open]);

  async function send(message) {
    const q = (message ?? text).trim();
    if (!q || busy) return;
    setText("");
    const history = msgs.filter((m) => m.role).map(({ role, content }) => ({ role, content }));
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setBusy(true);
    try {
      const r = await api.chat(q, history);
      setMode(r.mode);
      setMsgs((m) => [...m, { role: "assistant", content: r.reply, actions: r.actions || [] }]);
      if (r.actions?.length) onChanged();
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: `Sorry, that failed: ${e.message}` }]);
    } finally { setBusy(false); }
  }

  async function approve(idx, a) {
    try {
      await api.approveInbox(a.inbox_id);
      setMsgs((m) => m.map((x, i) => (i === idx ? { ...x, actions: x.actions.map((y) => (y === a ? { ...y, done: true } : y)) } : x)));
      onChanged();
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: `Could not approve: ${e.message}` }]);
    }
  }

  return (
    <>
      {!open && <button className="chat-fab" onClick={() => setOpen(true)} aria-label="Open assistant">Ask ReferralDesk</button>}
      {open && (
        <div className="chat-panel">
          <div className="chat-head">
            <div>
              <b>ReferralDesk assistant</b>
              <small>{mode === "claude" ? "Powered by Claude" : mode === "rules" ? "Rules mode (no AI key set)" : "Administrative help only"}</small>
            </div>
            <button onClick={() => setOpen(false)} aria-label="Close">×</button>
          </div>
          <div className="chat-body">
            {msgs.map((m, i) => (
              <div key={i} className={`bubble ${m.role}`}>
                {m.content}
                {(m.actions || []).map((a) => (
                  <div key={a.inbox_id} className="draft-card">
                    <div><b>{a.specialty}</b> referral for {a.patient}</div>
                    {a.done ? <span className="ok">Created</span>
                      : <button className="btn" onClick={() => approve(i, a)}>Approve and create</button>}
                  </div>
                ))}
              </div>
            ))}
            {busy && <div className="bubble assistant dim">Thinking…</div>}
            <div ref={end} />
          </div>
          {msgs.length < 3 && (
            <div className="chips">{SUGGESTIONS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
          )}
          <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask or request a referral…" />
            <button className="btn" disabled={busy || !text.trim()}>Send</button>
          </form>
        </div>
      )}
    </>
  );
}
