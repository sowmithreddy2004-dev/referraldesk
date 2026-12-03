import React, { useMemo, useState } from "react";
import { Icon, SOURCE_LABEL, timeAgo, useToast } from "../ui.jsx";
import { useVoiceInput } from "../voice.js";

const isToday = (iso) => {
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  return d.toDateString() === new Date().toDateString();
};

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export default function Home({ user, inbox, referrals, risks, claude, onAsk, onGo, onOpen, onNew }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const voice = useVoiceInput({
    onInterim: (t) => setText(t),
    onFinal: (t) => { setText(""); onAsk(t); },
    onError: (m) => toast(m, "warn"),
  });

  const review = inbox.filter((m) => m.status === "Needs review");
  const emergent = review.filter((m) => m.urgency === "Emergent");
  const ready = review.filter((m) => m.patient_id && m.specialty && m.urgency !== "Emergent" && !m.duplicate_of);
  const missing = review.filter((m) => !m.patient_id || !m.specialty);
  const overdue = referrals.filter((r) => r.status === "Overdue");
  const highRisk = risks.filter((r) => r.level === "high" && r.status !== "Overdue");

  // The few things worth doing next, most important first. Each has one obvious action.
  const todo = useMemo(() => {
    const t = [];
    emergent.forEach((m) => t.push({ tone: "bad", icon: "alert", title: `Possible emergency: ${m.patient_name || "unknown patient"}`,
      detail: `${SOURCE_LABEL[m.source] || m.source}, ${timeAgo(m.received_at)}. Make sure they're directed to urgent care.`,
      action: "Review", run: () => onGo("inbox") }));
    if (ready.length) t.push({ tone: "ok", icon: "check", title: `${ready.length} request${ready.length > 1 ? "s are" : " is"} ready to approve`,
      detail: "Patient and specialty are known, nothing is flagged.", action: ready.length > 1 ? "Approve all" : "Approve",
      run: () => onAsk("Approve all ready inbox requests") });
    if (missing.length) t.push({ tone: "warn", icon: "inbox", title: `${missing.length} request${missing.length > 1 ? "s need" : " needs"} a patient or specialty`,
      detail: "Fill them in, or ask the sender for the missing details.", action: "Review", run: () => onGo("inbox") });
    const seenRisk = new Set();
    highRisk.filter((r) => { const k = `${r.patient}|${r.specialty}`; if (seenRisk.has(k)) return false; seenRisk.add(k); return true; })
      .slice(0, 2).forEach((r) => t.push({ tone: "bad", icon: "clock", title: `${r.patient}'s ${r.specialty.toLowerCase()} referral is stuck`,
      detail: r.reasons[0], action: "Open", run: () => onOpen(r.referral_id) }));
    if (overdue.length) t.push({ tone: "bad", icon: "clock", title: `${overdue.length} referral${overdue.length > 1 ? "s are" : " is"} overdue`,
      detail: "Past the time promised to the patient.", action: "Show", run: () => onGo("referrals") });
    return t.slice(0, 5);
  }, [inbox, referrals, risks]); // eslint-disable-line react-hooks/exhaustive-deps

  const today = {
    requests: inbox.filter((m) => isToday(m.received_at)).length,
    created: referrals.filter((r) => isToday(r.created_at)).length,
    scheduled: referrals.filter((r) => r.status === "Scheduled").length,
    open: referrals.filter((r) => r.status !== "Completed").length,
  };
  const latest = [...inbox].sort((a, b) => new Date(b.received_at) - new Date(a.received_at)).slice(0, 5);
  const first = user.name.split(" ")[0];

  const suggestions = [
    ready.length ? "Approve everything that's ready" : "What's waiting in the inbox?",
    highRisk.length ? "Which referrals are at risk?" : "Which referrals are due soon?",
    "Refer Daniel Okafor to endocrinology, urgent",
    "Give me today's summary",
  ];

  function submit(e) {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    setText("");
    onAsk(q);
  }

  return (
    <div className="page home">
      <header className="home-head">
        <p className="home-date">{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</p>
        <h1>{greeting()}, {first}.</h1>
        <p className="home-status">
          {todo.length === 0 ? "You're all caught up." : `${todo.length} thing${todo.length > 1 ? "s" : ""} need${todo.length > 1 ? "" : "s"} you.`}
        </p>
      </header>

      <form className={`ask-bar ${voice.listening ? "listening" : ""}`} onSubmit={submit}>
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Ask or tell the assistant"
          placeholder={voice.listening ? "Listening…" : "Tell ReferralDesk what to do, or ask anything"} />
        {voice.supported && (
          <button type="button" className={`mic ${voice.listening ? "on" : ""}`} onClick={voice.start}
            aria-label={voice.listening ? "Stop listening" : "Speak"} title={voice.listening ? "Stop" : "Speak"}>
            <Icon name="mic" size={20} />
          </button>
        )}
        <button className="send" aria-label="Send" disabled={!text.trim()}><Icon name="send" size={18} /></button>
      </form>
      <div className="ask-hints">
        {suggestions.map((s) => <button key={s} onClick={() => onAsk(s)}>{s}</button>)}
        {!claude && <span className="muted small">Connect Claude in Settings so the assistant understands any wording.</span>}
      </div>

      <section className="home-block">
        <h2>Needs you now</h2>
        {todo.length === 0 ? (
          <div className="all-clear">
            <Icon name="check" size={22} />
            <div><b>Nothing waiting.</b><p className="muted">New requests from the web, partners, fax and voicemail will show up here.</p></div>
          </div>
        ) : (
          <ul className="todo">
            {todo.map((t, i) => (
              <li key={i} className={`todo-${t.tone}`}>
                <span className="todo-icon"><Icon name={t.icon} size={18} /></span>
                <div className="todo-text"><b>{t.title}</b><span>{t.detail}</span></div>
                <button className="btn btn-small" onClick={t.run}>{t.action}</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="home-cols">
        <section className="home-block">
          <div className="block-head"><h2>Today</h2><button className="link-btn" onClick={() => onGo("report")}>See reports</button></div>
          <div className="glance">
            <div><b>{today.requests}</b><span>new requests</span></div>
            <div><b>{today.created}</b><span>referrals created</span></div>
            <div><b>{today.scheduled}</b><span>scheduled</span></div>
            <div><b>{today.open}</b><span>open in total</span></div>
          </div>
        </section>

        <section className="home-block">
          <div className="block-head"><h2>Latest requests</h2><button className="link-btn" onClick={() => onGo("inbox")}>Open inbox</button></div>
          {latest.length === 0 ? (
            <p className="muted">No requests yet. <button className="link-btn" onClick={() => onGo("channels")}>Set up ways to receive referrals</button></p>
          ) : (
            <ul className="latest">
              {latest.map((m) => (
                <li key={m.id}>
                  <button onClick={() => (m.referral_id ? onOpen(m.referral_id) : onGo("inbox"))}>
                    <span className="latest-who">{m.patient_name || (m.submitter?.patient ? `${m.submitter.patient.first_name} ${m.submitter.patient.last_name}` : "Unknown patient")}</span>
                    <span className="latest-what">{m.specialty || "Specialty unclear"}, {SOURCE_LABEL[m.source] || m.source}</span>
                    <span className={`latest-state st-${m.status.replace(" ", "-").toLowerCase()}`}>{m.status === "Needs review" ? "To review" : m.status}</span>
                    <span className="latest-time">{timeAgo(m.received_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <p className="home-foot muted small">
        Shortcuts: <b>C</b> assistant, <b>N</b> new referral, <b>2</b> inbox. <button className="link-btn" onClick={onNew}>Create a referral by hand</button>
      </p>
    </div>
  );
}
