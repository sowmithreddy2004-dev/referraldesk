import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Kbd, copyText, useToast } from "../ui.jsx";

const STARTERS = [
  "How are we doing today?",
  "What's waiting in the inbox?",
  "Approve everything that's ready",
  "Which referrals are due soon?",
  "Refer Daniel Okafor to endocrinology, urgent",
  "Why is Aisha's orthopedics referral stuck?",
  "Mark all scheduled referrals completed",
  "Which providers take NET-A?",
];

const KEY = "rd.chat";
function loadHistory() {
  try { return JSON.parse(window.sessionStorage.getItem(KEY)) || null; } catch { return null; }
}

export default function ChatPanel({ open, setOpen, user, onChanged, onNavigate }) {
  const toast = useToast();
  const greeting = { role: "assistant", content: `Hi ${user.name.split(" ")[0]}. Ask me anything about referrals, the inbox, patients, providers or partners, or just tell me what to do: approve requests, create or update referrals, assign providers, add notes. Every change I make is recorded in the referral's history.` };
  const [msgs, setMsgs] = useState(() => loadHistory() || [greeting]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState(null);
  const [auto, setAuto] = useState(true);
  const [aiError, setAiError] = useState(null);
  const end = useRef(null);
  const input = useRef(null);

  useEffect(() => { try { window.sessionStorage.setItem(KEY, JSON.stringify(msgs.slice(-40))); } catch { /* storage unavailable */ } }, [msgs]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs, open, busy]);
  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const onKey = (e) => { if (e.key === "Escape" && !document.querySelector(".scrim")) setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  async function send(message) {
    const q = (message ?? text).trim();
    if (!q || busy) return;
    setText("");
    const history = msgs.filter((m) => m.role === "user" || m.role === "assistant").map(({ role, content }) => ({ role, content }));
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setBusy(true);
    try {
      const r = await api.chat(q, history);
      setMode(r.mode);
      setAuto(r.auto_apply !== false);
      setAiError(r.ai_error || null);
      setMsgs((m) => [...m, { role: "assistant", content: r.reply, actions: r.actions || [] }]);
      if ((r.actions || []).some((a) => a.type === "done" && a.ok)) onChanged();
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: `That didn't work: ${e.message}`, error: true }]);
    } finally { setBusy(false); }
  }

  function patchAction(msgIdx, actId, patch) {
    setMsgs((m) => m.map((x, i) => (i !== msgIdx ? x : { ...x, actions: x.actions.map((a) => (a.id === actId ? { ...a, ...patch } : a)) })));
  }

  async function confirm(msgIdx, a) {
    patchAction(msgIdx, a.id, { state: "working" });
    try {
      const r = await api.confirmAction(a.id);
      patchAction(msgIdx, a.id, { state: r.status });
      setMsgs((m) => [...m, { role: "result", content: r.text, failed: r.status !== "done", secret: r.secret,
        actions: r.navigate ? [{ type: "navigate", ...r.navigate }] : [] }]);
      if (r.status === "done") onChanged();
    } catch (e) {
      patchAction(msgIdx, a.id, { state: "failed" });
      toast(e.message, "error");
    }
  }

  async function cancel(msgIdx, a) {
    try { await api.cancelAction(a.id); } catch { /* already handled */ }
    patchAction(msgIdx, a.id, { state: "cancelled" });
  }

  function clear() {
    setMsgs([greeting]);
  }

  if (!open) {
    return (
      <button className="chat-fab" onClick={() => setOpen(true)} aria-label="Open the assistant">
        Ask ReferralDesk <Kbd>C</Kbd>
      </button>
    );
  }

  return (
    <aside className="assistant" aria-label="Assistant">
      <header className="assistant-head">
        <div>
          <b>Assistant</b>
          <small>
            {mode === "claude" ? "Powered by Claude" : aiError ? "Claude unavailable: using simple mode" : "Simple mode: connect Claude in Settings"}
            {auto ? ". Makes changes when asked." : ". Asks before changes."}
          </small>
        </div>
        <div className="assistant-tools">
          <button onClick={clear} title="Start over">Clear</button>
          <button onClick={() => setOpen(false)} aria-label="Close assistant">Close</button>
        </div>
      </header>

      <div className="assistant-body">
        {msgs.map((m, i) => (
          <div key={i} className={`msg msg-${m.role} ${m.failed || m.error ? "msg-failed" : ""}`}>
            <div className="msg-text">{m.content}</div>
            {m.secret && (
              <div className="secret">
                <code>{m.secret}</code>
                <button className="btn btn-small" onClick={() => copyText(m.secret, toast)}>Copy key</button>
              </div>
            )}
            {(m.actions || []).filter((a) => a.type === "done").map((a) => (
              <div key={a.id} className={`done-card ${a.ok ? "" : "done-failed"}`}>
                <span className="done-mark" aria-hidden="true">{a.ok ? "\u2713" : "!"}</span>
                <div>
                  <p>{a.ok ? a.summary : a.text}</p>
                  {a.secret && (
                    <div className="secret">
                      <code>{a.secret}</code>
                      <button className="btn btn-small" onClick={() => copyText(a.secret, toast)}>Copy key</button>
                    </div>
                  )}
                </div>
              </div>
            ))}
            {(m.actions || []).filter((a) => a.type === "confirm").map((a) => (
              <div key={a.id} className={`confirm-card state-${a.state || "proposed"}`}>
                <p>{a.summary}</p>
                {!a.state || a.state === "working" ? (
                  <div className="confirm-buttons">
                    <button className="btn btn-primary btn-small" disabled={a.state === "working"} onClick={() => confirm(i, a)}>
                      {a.state === "working" ? "Working…" : "Confirm"}
                    </button>
                    <button className="btn btn-quiet btn-small" disabled={a.state === "working"} onClick={() => cancel(i, a)}>Cancel</button>
                  </div>
                ) : (
                  <span className="confirm-state">{a.state === "done" ? "Done" : a.state === "cancelled" ? "Cancelled" : "Didn't work"}</span>
                )}
              </div>
            ))}
            {(m.actions || []).some((a) => a.type === "navigate") && (
              <div className="nav-chips">
                {m.actions.filter((a) => a.type === "navigate").map((a, k) => (
                  <button key={k} onClick={() => onNavigate(a)}>{a.label || "Open"}</button>
                ))}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg msg-assistant msg-busy">Working on it…</div>}
        <div ref={end} />
      </div>

      {msgs.length <= 2 && (
        <div className="starters">
          {STARTERS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
        </div>
      )}

      {aiError && mode !== "claude" && <p className="assistant-warn">Claude didn't answer ({aiError}). Check the key in Settings.</p>}
      <form className="assistant-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea ref={input} rows={2} value={text} onChange={(e) => setText(e.target.value)}
          placeholder="Ask a question or say what to do"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button className="btn btn-primary" disabled={busy || !text.trim()}>Send</button>
      </form>
    </aside>
  );
}
