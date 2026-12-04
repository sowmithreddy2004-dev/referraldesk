import React, { useCallback, useEffect, useRef, useState } from "react";
import Home from "./components/Home.jsx";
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
import { Icon, Kbd, SOURCE_LABEL, ToastProvider, applyBrand, useToast } from "./ui.jsx";

const NAV = [
  { group: "Work", items: [
    { key: "home", label: "Home", icon: "home" },
    { key: "inbox", label: "Inbox", icon: "inbox" },
    { key: "referrals", label: "Referrals", icon: "referrals" },
  ] },
  { group: "Network", items: [
    { key: "providers", label: "Providers", icon: "providers" },
    { key: "channels", label: "Get referrals", icon: "sources" },
  ] },
  { group: "", items: [
    { key: "report", label: "Reports", icon: "report" },
    { key: "settings", label: "Settings", icon: "settings" },
  ] },
];
const ALL = NAV.flatMap((g) => g.items.map((i) => i.key));
const KEYS = { 1: "home", 2: "inbox", 3: "referrals", 4: "providers", 5: "channels", 6: "settings" };

function viewFromHash() {
  const h = window.location.hash.replace("#", "");
  if (h === "summary") return "report";
  return ALL.includes(h) ? h : "home";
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
        ? <Shell user={user} onSignOut={async () => {
            await api.logout().catch(() => {});
            window.history.replaceState(null, "", window.location.pathname);
            setUser(null); check();
          }} />
        : <SignIn state={state} onSignedIn={(u) => {
            // Every sign-in lands on the Home dashboard.
            window.history.replaceState(null, "", `${window.location.pathname}#home`);
            setUser(u); setState({ ...state, needs_setup: false });
          }} />}
    </ToastProvider>
  );
}

function Shell({ user, onSignOut }) {
  const toast = useToast();
  // Opening the app always starts on the Home dashboard; links inside the app move on from there.
  const [view, setView] = useState("home");
  useEffect(() => { window.history.replaceState(null, "", `${window.location.pathname}#home`); }, []);
  const [brand, setBrand] = useState(null);
  const [referrals, setReferrals] = useState([]);
  const [inbox, setInbox] = useState([]);
  const [patients, setPatients] = useState([]);
  const [risks, setRisks] = useState([]);
  const [aiStatus, setAiStatus] = useState(null);
  const [offline, setOffline] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [showNew, setShowNew] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showAccount, setShowAccount] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatSeed, setChatSeed] = useState(null);
  const seen = useRef(null);

  const refreshReferrals = useCallback(async () => {
    try { setReferrals(await api.listReferrals()); setOffline(false); } catch { setOffline(true); }
  }, []);
  const refreshInbox = useCallback(async () => {
    try {
      const items = await api.listInbox();
      setInbox(items);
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
    } catch { /* covered by the offline banner */ }
  }, [toast]);
  const refreshRisks = useCallback(() => api.atRisk().then((r) => setRisks(r.referrals)).catch(() => {}), []);
  const refreshPatients = useCallback(() => api.listPatients().then(setPatients).catch(() => {}), []);
  const refreshAll = useCallback(() => Promise.all([refreshReferrals(), refreshInbox(), refreshRisks()]),
    [refreshReferrals, refreshInbox, refreshRisks]);

  useEffect(() => {
    refreshAll();
    refreshPatients();
    api.aiStatus().then(setAiStatus).catch(() => {});
    api.settings().then((b) => { setBrand(b); applyBrand(b.brand_color); }).catch(() => {});
    const t = setInterval(() => { if (!document.hidden) { refreshReferrals(); refreshInbox(); } }, 4000);
    const r = setInterval(() => { if (!document.hidden) refreshRisks(); }, 20000);
    return () => { clearInterval(t); clearInterval(r); };
  }, [refreshAll, refreshPatients, refreshReferrals, refreshInbox, refreshRisks]);

  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = useCallback((v) => {
    setView(v);
    window.history.replaceState(null, "", `#${v}`);
    document.querySelector(".main")?.scrollTo(0, 0);
  }, []);

  /** Open the assistant, optionally sending a message straight away. */
  const ask = useCallback((text) => {
    setChatSeed(text ? { text, at: Date.now() } : null);
    setChatOpen(true);
  }, []);

  useEffect(() => {
    function onKey(e) {
      if (e.target.closest("input, textarea, select, [contenteditable]") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (showNew || selectedId || showAccount || document.querySelector(".scrim")) return;
      if (KEYS[e.key]) go(KEYS[e.key]);
      else if (e.key === "n") { e.preventDefault(); setShowNew(true); }
      else if (e.key === "c") { e.preventDefault(); ask(); }
      else if (e.key === "?") setShowHelp((s) => !s);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, ask, showNew, selectedId, showAccount]);

  const needsReview = inbox.filter((m) => m.status === "Needs review");
  const emergent = needsReview.filter((m) => m.urgency === "Emergent").length;
  const badge = { inbox: needsReview.length, referrals: risks.filter((r) => r.level === "high").length };
  const claude = !!aiStatus && aiStatus.provider !== "rules";
  const initials = user.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const ready = needsReview.filter((m) => m.patient_id && m.specialty && m.urgency !== "Emergent" && !m.duplicate_of).length;

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <button className="brand" onClick={() => go("home")} title="Home">
          {brand?.logo_url ? <img src={brand.logo_url} alt="" className="brand-logo" /> : <span className="brand-mark" aria-hidden="true">R</span>}
          <span className="brand-name">{brand?.org_name || "ReferralDesk"}</span>
        </button>

        <div className="side-actions">
          <button className="side-ask" onClick={() => ask()}>
            <Icon name="mic" size={18} /><span>Ask the assistant</span><Kbd>C</Kbd>
          </button>
          <button className="side-new" onClick={() => setShowNew(true)}>
            <Icon name="plus" size={18} /><span>New referral</span><Kbd>N</Kbd>
          </button>
        </div>

        {NAV.map((g, gi) => (
          <div className="nav-group" key={gi}>
            {g.group && <div className="nav-label">{g.group}</div>}
            <ul className="nav">
              {g.items.map((it) => (
                <li key={it.key}>
                  <button className={view === it.key ? "on" : ""} onClick={() => go(it.key)} aria-current={view === it.key ? "page" : undefined}>
                    <Icon name={it.icon} size={18} />
                    <span>{it.label}</span>
                    {badge[it.key] > 0 && <span className={`count ${it.key === "inbox" && emergent ? "count-hot" : ""}`}>{badge[it.key]}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}

        <div className="sidebar-foot">
          <button className={`ai-line ${claude ? "on" : ""}`} onClick={() => go("settings")}
            title={claude ? "Claude reads requests and powers the assistant" : "Connect Claude in Settings"}>
            <span className="dot" /> {claude ? "Claude connected" : "Connect Claude"}
          </button>
          <button className="me" onClick={() => setShowAccount(true)} title="Account, team and password">
            <span className="avatar" aria-hidden="true">{initials}</span>
            <span className="me-name">{user.name}<small>{user.role === "admin" ? "Admin" : "Coordinator"}</small></span>
          </button>
        </div>
      </nav>

      <main className="main">
        {offline && <div className="banner banner-error">The server isn't answering. Changes won't save until it's back; this page keeps retrying.</div>}
        {view === "home" && (
          <Home user={user} inbox={inbox} referrals={referrals} risks={risks} claude={claude}
            onAsk={ask} onGo={go} onOpen={setSelectedId} onNew={() => setShowNew(true)} />
        )}
        {view === "inbox" && (
          <Inbox items={inbox} patients={patients} onChanged={refreshAll} onOpenReferral={setSelectedId} onPatientsChanged={refreshPatients} />
        )}
        {view === "referrals" && <Referrals referrals={referrals} onOpen={setSelectedId} onChanged={refreshReferrals} />}
        {view === "providers" && <Providers />}
        {view === "channels" && <Channels onChanged={refreshAll} />}
        {view === "report" && <Summary onOpen={setSelectedId} />}
        {view === "settings" && (
          <Settings user={user} onSaved={(b) => { setBrand(b); applyBrand(b.brand_color); api.aiStatus().then(setAiStatus).catch(() => {}); }} />
        )}
      </main>

      <ChatPanel open={chatOpen} setOpen={setChatOpen} seed={chatSeed} user={user} claude={claude} onChanged={refreshAll}
        context={{ review: needsReview.length, ready, risks: risks.length }}
        onNavigate={(a) => { if (a.referral_id) setSelectedId(a.referral_id); else if (a.view) go(a.view === "summary" ? "report" : a.view); }} />

      {selectedId && <ReferralDetail referralId={selectedId} onClose={() => setSelectedId(null)} onChanged={refreshAll} />}
      {showNew && (
        <NewReferralForm patients={patients} onClose={() => setShowNew(false)} onPatientAdded={refreshPatients}
          onCreated={(r) => { setShowNew(false); refreshReferrals(); go("referrals"); setSelectedId(r.id); }} />
      )}
      {showHelp && <HelpOverlay onClose={() => setShowHelp(false)} />}
      {showAccount && (
        <AccountDialog user={user} onClose={() => setShowAccount(false)} onSignOut={onSignOut}
          onHelp={() => { setShowAccount(false); setShowHelp(true); }} />
      )}
    </div>
  );
}

function HelpOverlay({ onClose }) {
  const rows = [
    ["Anywhere", [["1 – 6", "Home, Inbox, Referrals, Providers, Get referrals, Settings"], ["C", "Ask the assistant"], ["N", "New referral"], ["?", "Show or hide this list"]]],
    ["Inbox", [["J K", "Next or previous request"], ["A", "Create the referral"], ["D", "Dismiss"], ["X", "Select for bulk approval"], ["/", "Search"]]],
    ["Referrals", [["/", "Search"], ["B T", "Board or table"]]],
  ];
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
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
