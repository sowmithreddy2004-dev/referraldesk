import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon, Kbd, copyText, useToast } from "../ui.jsx";
import { speak, useVoiceInput } from "../voice.js";

const KEY = "rd.chat";
function loadHistory() {
  try { return JSON.parse(window.sessionStorage.getItem(KEY)) || null; } catch { return null; }
}
function loadBool(k, d) {
  try { const v = window.localStorage.getItem(k); return v === null ? d : v === "1"; } catch { return d; }
}

export default function ChatPanel({ open, setOpen, seed, user, claude, context, onChanged, onNavigate }) {
  const toast = useToast();
  const first = user.name.split(" ")[0];
  const greeting = { role: "assistant", content: `Hi ${first}. Tell me what you need, by typing or with the microphone. I can review and approve requests, create and update referrals, find providers, write messages and answer questions about anything here.` };
  const [msgs, setMsgs] = useState(() => loadHistory() || [greeting]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiError, setAiError] = useState(null);
  const [talk, setTalk] = useState(() => loadBool("rd.talk", false));
  const end = useRef(null);
  const input = useRef(null);
  const lastSeed = useRef(null);
  const sendRef = useRef(null);

  const voice = useVoiceInput({
    onInterim: (t) => setText(t),
    onFinal: (t) => { setText(""); sendRef.current?.(t); },
    onError: (m) => toast(m, "warn"),
  });

  useEffect(() => { try { window.sessionStorage.setItem(KEY, JSON.stringify(msgs.slice(-40))); } catch { /* storage unavailable */ } }, [msgs]);
  useEffect(() => { try { window.localStorage.setItem("rd.talk", talk ? "1" : "0"); } catch { /* ignore */ } }, [talk]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs, open, busy]);
  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const onKey = (e) => { if (e.key === "Escape" && !document.querySelector(".scrim")) setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);
  // A message handed over from the Home bar or a one-click action.
  useEffect(() => {
    if (open && seed && seed.at !== lastSeed.current) { lastSeed.current = seed.at; send(seed.text); }
  }, [open, seed]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(message) {
    const q = (message ?? text).trim();
    if (!q || busy) return;
    setText("");
    const history = msgs.filter((m) => m.role === "user" || m.role === "assistant").map(({ role, content }) => ({ role, content }));
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setBusy(true);
    try {
      const r = await api.chat(q, history);
      setAiError(r.ai_error || null);
      setMsgs((m) => [...m, { role: "assistant", content: r.reply, actions: r.actions || [] }]);
      if ((r.actions || []).some((a) => a.type === "done" && a.ok)) onChanged();
      if (talk) speak(r.reply);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: `That didn't work: ${e.message}`, error: true }]);
    } finally { setBusy(false); }
  }

  sendRef.current = send;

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
    } catch (e) { patchAction(msgIdx, a.id, { state: "failed" }); toast(e.message, "error"); }
  }
  async function cancel(msgIdx, a) {
    try { await api.cancelAction(a.id); } catch { /* already handled */ }
    patchAction(msgIdx, a.id, { state: "cancelled" });
  }

  const starters = [
    context.ready ? `Approve the ${context.ready} ready request${context.ready > 1 ? "s" : ""}` : "What's waiting in the inbox?",
    context.risks ? "Which referrals are at risk, and what should I do?" : "Which referrals are due soon?",
    "Give me today's summary",
    "Refer Maria Gonzalez to cardiology, urgent",
    "Which providers take NET-A?",
  ];

  if (!open) {
    return (
      <button className="chat-fab" onClick={() => setOpen(true)} aria-label="Open the assistant">
        <Icon name="mic" size={18} /> Assistant <Kbd>C</Kbd>
      </button>
    );
  }

  return (
    <aside className="assistant" aria-label="Assistant">
      <header className="assistant-head">
        <div>
          <b>Assistant</b>
          <small>{claude ? "Powered by Claude" : aiError ? "Claude didn't answer: simple mode" : "Simple mode. Connect Claude in Settings for any wording."}</small>
        </div>
        <div className="assistant-tools">
          <button className={talk ? "on" : ""} onClick={() => { setTalk(!talk); if (talk) window.speechSynthesis?.cancel(); }}
            aria-pressed={talk} title={talk ? "Stop reading replies aloud" : "Read replies aloud"}>
            <Icon name={talk ? "speaker" : "speakerOff"} size={17} />
          </button>
          <button onClick={() => setMsgs([greeting])} title="Start a new conversation">New</button>
          <button onClick={() => setOpen(false)} aria-label="Close assistant"><Icon name="close" size={17} /></button>
        </div>
      </header>

      <div className="assistant-body">
        {msgs.map((m, i) => (
          <div key={i} className={`msg msg-${m.role} ${m.failed || m.error ? "msg-failed" : ""}`}>
            <div className="msg-text">{m.content}</div>
            {m.secret && (
              <div className="secret"><code>{m.secret}</code><button className="btn btn-small" onClick={() => copyText(m.secret, toast)}>Copy key</button></div>
            )}
            {(m.actions || []).filter((a) => a.type === "done").map((a) => (
              <div key={a.id} className={`done-card ${a.ok ? "" : "done-failed"}`}>
                <span className="done-mark" aria-hidden="true">{a.ok ? "✓" : "!"}</span>
                <div>
                  <p>{a.ok ? a.summary : a.text}</p>
                  {a.secret && <div className="secret"><code>{a.secret}</code><button className="btn btn-small" onClick={() => copyText(a.secret, toast)}>Copy key</button></div>}
                </div>
              </div>
            ))}
            {(m.actions || []).filter((a) => a.type === "confirm").map((a) => (
              <div key={a.id} className={`confirm-card state-${a.state || "proposed"}`}>
                <p>{a.summary}</p>
                {!a.state || a.state === "working" ? (
                  <div className="confirm-buttons">
                    <button className="btn btn-primary btn-small" disabled={a.state === "working"} onClick={() => confirm(i, a)}>{a.state === "working" ? "Working…" : "Confirm"}</button>
                    <button className="btn btn-quiet btn-small" disabled={a.state === "working"} onClick={() => cancel(i, a)}>Cancel</button>
                  </div>
                ) : <span className="confirm-state">{a.state === "done" ? "Done" : a.state === "cancelled" ? "Cancelled" : "Didn't work"}</span>}
              </div>
            ))}
            {(m.actions || []).some((a) => a.type === "navigate") && (
              <div className="nav-chips">
                {m.actions.filter((a) => a.type === "navigate").map((a, k) => <button key={k} onClick={() => onNavigate(a)}>{a.label || "Open"}</button>)}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg msg-assistant msg-busy"><span className="typing" aria-label="Working"><i /><i /><i /></span></div>}
        <div ref={end} />
      </div>

      {msgs.length <= 2 && !busy && (
        <div className="starters">{starters.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
      )}

      <form className={`assistant-input ${voice.listening ? "listening" : ""}`} onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea ref={input} rows={1} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={voice.listening ? "Listening… speak now" : "Ask, or say what to do"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        {voice.supported && (
          <button type="button" className={`mic ${voice.listening ? "on" : ""}`} onClick={voice.start}
            aria-label={voice.listening ? "Stop listening" : "Speak"} title={voice.listening ? "Stop" : "Speak"}>
            <Icon name="mic" size={19} />
          </button>
        )}
        <button className="send" disabled={busy || !text.trim()} aria-label="Send"><Icon name="send" size={17} /></button>
      </form>
    </aside>
  );
}
