import React, { useCallback, useEffect, useState } from "react";
import Inbox from "./components/Inbox.jsx";
import Referrals from "./components/Referrals.jsx";
import Channels from "./components/Channels.jsx";
import Providers from "./components/Providers.jsx";
import Settings from "./components/Settings.jsx";
import Summary from "./components/Summary.jsx";
import ReferralDetail from "./components/ReferralDetail.jsx";
import NewReferralForm from "./components/NewReferralForm.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import AccountDialog from "./components/AccountDialog.jsx";
import SignIn from "./pages/SignIn.jsx";
import { api } from "./api.js";
import { Kbd, SOURCE_LABEL, ToastProvider, applyBrand, useToast } from "./ui.jsx";

const VIEWS = [
  { key: "inbox", label: "Inbox", hint: "1" },
  { key: "referrals", label: "Referrals", hint: "2" },
  { key: "summary", label: "Daily summary", hint: "3" },
  { key: "providers", label: "Providers", hint: "4" },
  { key: "channels", label: "Get referrals", hint: "5" },
  { key: "settings", label: "Settings", hint: "6" },
];

function viewFromHash() {
  const h = window.location.hash.replace("#", "");
  return VIEWS.some((v) => v.key === h) ? h : "inbox";
}

export default function App() {
  const [state, setState] = useState(null);
  const [user, setUser] = useState(null);

  const check = useCallback(() => {
    api.authState().then((s) => { setState(s); setUser(s.user); }).catch(() => setState({ offline: true }));
  }, []);
  useEffect(() => {
    check();
    const out = () => setUser(null);
    window.addEventListener("rd:signed-out", out);
    return () => window.removeEventListener("rd:signed-out", out);
  }, [check]);

  if (!state) return <div className="boot" aria-busy="true" />;
  if (state.offline) {
    return <div className="boot"><p>The server is not answering. <button className="btn btn-small" onClick={check}>Try again</button></p></div>;
  }
  return (
    <ToastProvider>
      {user
        ? <Shell user={user} onSignOut={async () => { await api.logout().catch(() => {}); setUser(null); check(); }} />
        : <SignIn state={state} onSignedIn={(u) => { setUser(u); setState({ ...state, needs_setup: false }); }} />}
    </ToastProvider>
  );
}

function Shell({ user, onSignOut }) {
  const toast = useToast();
  const [view, setView] = useState(viewFromHash);
  const [brand, setBrand] = useState(null);
  const seen = React.useRef(null);
  const [referrals, setReferrals] = useState([]);
  const [inbox, setInbox] = useState([]);
  const [patients, setPatients] = useState([]);
  const [aiStatus, setAiStatus] = useState(null);
  const [offline, setOffline] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [showNew, setShowNew] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showAccount, setShowAccount] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);

  const refreshReferrals = useCallback(async () => {
    try {
      setReferrals(await api.listReferrals());
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);
  const refreshInbox = useCallback(async () => {
    try {
      const items = await api.listInbox();
      setInbox(items);
      // Tell the coordinator when something new arrives, wherever they are in the app.
      const ids = new Set(items.map((m) => m.id));
      if (seen.current) {
        const fresh = items.filter((m) => !seen.current.has(m.id) && m.source !== "chat");
        if (fresh.length) {
          const where = [...new Set(fresh.map((m) => SOURCE_LABEL[m.source] || m.source))].join(", ");
          const auto = fresh.filter((m) => m.status === "Auto-created").length;
          toast(`${fresh.length} new request${fresh.length > 1 ? "s" : ""} (${where})${auto ? `, ${auto} already became a referral` : ""}`,
            "ok", { label: "Show", run: () => { window.location.hash = "inbox"; } });
        }
      }
      seen.current = ids;
    } catch { /* covered by offline banner */ }
  }, [toast]);
  const refreshPatients = useCallback(() => api.listPatients().then(setPatients).catch(() => {}), []);
  const refreshAll = useCallback(() => Promise.all([refreshReferrals(), refreshInbox()]), [refreshReferrals, refreshInbox]);

  useEffect(() => {
    refreshAll();
    refreshPatients();
    api.aiStatus().then(setAiStatus).catch(() => {});
    api.settings().then((b) => { setBrand(b); applyBrand(b.brand_color); }).catch(() => {});
    // Poll so work done by the background matcher and new outside requests appear on their own.
    const t = setInterval(() => { if (!document.hidden) refreshAll(); }, 4000);
    return () => clearInterval(t);
  }, [refreshAll, refreshPatients]);

  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = useCallback((v) => {
    setView(v);
    window.history.replaceState(null, "", `#${v}`);
  }, []);

  useEffect(() => {
    function onKey(e) {
      if (e.target.closest("input, textarea, select, [contenteditable]") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (showNew || selectedId || showAccount) return;
      if (e.key === "1") go("inbox");
      else if (e.key === "2") go("referrals");
      else if (e.key === "3") go("summary");
      else if (e.key === "4") go("providers");
      else if (e.key === "5") go("channels");
      else if (e.key === "6") go("settings");
      else if (e.key === "n") { e.preventDefault(); setShowNew(true); }
      else if (e.key === "?") setShowHelp((s) => !s);
      else if (e.key === "c") { e.preventDefault(); setChatOpen(true); }
      else if (e.key === "Escape") setShowHelp(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, showNew, selectedId, showAccount]);

  const needsReview = inbox.filter((m) => m.status === "Needs review");
  const emergent = needsReview.filter((m) => m.urgency === "Emergent").length;
  const overdue = referrals.filter((r) => r.status === "Overdue").length;
  const counts = { inbox: needsReview.length, referrals: overdue, channels: null };

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <div className="brand">
          {brand?.logo_url ? <img src={brand.logo_url} alt="" className="brand-logo" /> : (
            <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
              <rect x="1" y="1" width="24" height="24" rx="7" fill="none" stroke="currentColor" strokeWidth="2" />
              <path d="M7 13h7m0 0-3-3m3 3-3 3M17 8v10" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          )}
          <span title={brand?.org_name}>{brand?.org_name || "ReferralDesk"}</span>
        </div>

        <button className="new-btn" onClick={() => setShowNew(true)}>
          New referral <Kbd>N</Kbd>
        </button>

        <ul className="nav">
          {VIEWS.map((v) => (
            <li key={v.key}>
              <button className={view === v.key ? "on" : ""} onClick={() => go(v.key)} aria-current={view === v.key ? "page" : undefined}>
                <span>{v.label}</span>
                {counts[v.key] > 0 && (
                  <span className={`count ${v.key === "inbox" && emergent ? "count-hot" : ""}`}>{counts[v.key]}</span>
                )}
              </button>
            </li>
          ))}
        </ul>

        <div className="sidebar-foot">
          <a className="public-link" href="/refer" target="_blank" rel="noreferrer">Open the public referral form</a>
          <div className="ai-chip" title="How incoming text is read">
            <span className={`dot ${aiStatus?.provider && aiStatus.provider !== "rules" ? "dot-on" : ""}`} />
            {aiStatus ? (aiStatus.provider === "rules" ? "Rule-based triage" : "Claude triage") : "Triage"}
          </div>
          <button className="help-link" onClick={() => setShowHelp(true)}>Keyboard shortcuts <Kbd>?</Kbd></button>
          <button className="me" onClick={() => setShowAccount(true)} title="Account, password and team">
            <span className="avatar" aria-hidden="true">{user.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()}</span>
            <span className="me-name">{user.name}</span>
          </button>
        </div>
      </nav>

      <main className="main">
        {offline && (
          <div className="banner banner-error">The server is not answering. Changes will not save until it is back; this page retries every few seconds.</div>
        )}
        {view === "inbox" && (
          <Inbox items={inbox} patients={patients} onChanged={refreshAll} onOpenReferral={setSelectedId}
            onPatientsChanged={refreshPatients} />
        )}
        {view === "referrals" && (
          <Referrals referrals={referrals} onOpen={setSelectedId} onChanged={refreshReferrals} />
        )}
        {view === "channels" && <Channels onChanged={refreshAll} />}
        {view === "providers" && <Providers />}
        {view === "summary" && <Summary onOpen={setSelectedId} />}
        {view === "settings" && <Settings user={user} onSaved={(b) => { setBrand(b); applyBrand(b.brand_color); }} />}
      </main>

      <ChatPanel open={chatOpen} setOpen={setChatOpen} user={user} onChanged={refreshAll}
        onNavigate={(a) => { if (a.referral_id) setSelectedId(a.referral_id); else if (a.view) go(a.view); }} />

      {selectedId && (
        <ReferralDetail referralId={selectedId} onClose={() => setSelectedId(null)} onChanged={refreshReferrals} />
      )}
      {showNew && (
        <NewReferralForm
          patients={patients}
          onClose={() => setShowNew(false)}
          onCreated={(r) => { setShowNew(false); refreshReferrals(); go("referrals"); setSelectedId(r.id); }}
        />
      )}
      {showHelp && <HelpOverlay onClose={() => setShowHelp(false)} />}
      {showAccount && <AccountDialog user={user} onClose={() => setShowAccount(false)} onSignOut={onSignOut} />}
    </div>
  );
}

function HelpOverlay({ onClose }) {
  const rows = [
    ["Anywhere", [["1 – 6", "Inbox, Referrals, Daily summary, Providers, Get referrals, Settings"], ["N", "New referral"], ["C", "Ask the assistant"], ["?", "Show or hide this list"]]],
    ["Inbox", [["J K", "Next or previous request"], ["A", "Create the referral"], ["D", "Dismiss"], ["X", "Select for bulk approval"], ["/", "Search the inbox"]]],
    ["Referrals", [["/", "Search referrals"], ["B T", "Board or table view"]]],
  ];
  return (
    <div className="scrim" onClick={onClose}>
      <div className="dialog help" role="dialog" aria-label="Keyboard shortcuts" onClick={(e) => e.stopPropagation()}>
        <h2>Keyboard shortcuts</h2>
        {rows.map(([group, keys]) => (
          <section key={group}>
            <h3>{group}</h3>
            {keys.map(([k, d]) => (
              <div className="help-row" key={k}><span>{k.split(" ").map((x) => <Kbd key={x}>{x}</Kbd>)}</span><span>{d}</span></div>
            ))}
          </section>
        ))}
        <div className="dialog-actions"><button className="btn" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}
