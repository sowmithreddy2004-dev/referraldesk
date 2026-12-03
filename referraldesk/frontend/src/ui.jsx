import React, { createContext, useCallback, useContext, useState } from "react";

export const SPECIALTIES = ["Cardiology", "Dermatology", "Orthopedics", "Endocrinology"];
export const STATUSES = ["New", "Matching", "Scheduled", "Overdue", "Completed"];

export const SOURCE_LABEL = {
  fax: "Fax", email: "Email", portal: "Patient portal", phone: "Voicemail", ehr_fhir: "EHR",
  csv: "CSV import", chat: "Chat draft", web_form: "Online form", partner_api: "Partner API", sms: "Text message",
};

export const SPECIALTY_WORDS = {
  Cardiology: ["cardio", "heart", "chest pain", "palpitation", "arrhythmia", "afib", "hypertension", "blood pressure", "ekg", "ecg", "murmur"],
  Dermatology: ["dermat", "skin", "rash", "mole", "eczema", "psoriasis", "acne", "lesion", "melanoma"],
  Orthopedics: ["orthop", "knee", "hip", "shoulder", "fracture", "bone", "joint", "back pain", "acl", "tendon", "sprain"],
  Endocrinology: ["endocrin", "diabet", "thyroid", "insulin", "a1c", "hormone", "glucose"],
};
const URGENT_WORDS = ["stat", "emergency", "crushing", "shortness of breath", "urgent", "asap", "severe", "worsening", "soon"];

export function fullName(p) {
  return p ? `${p.first_name} ${p.last_name}` : "";
}

export function timeAgo(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

/** SLA status for a referral: {label, tone} where tone is ok | soon | late | done */
export function slaInfo(r) {
  if (r.status === "Completed") return { label: "Done", tone: "done" };
  if (r.status === "Scheduled") return { label: "Scheduled", tone: "done" };
  if (!r.sla_due_at) return { label: "No due date", tone: "ok" };
  const due = new Date(r.sla_due_at.endsWith("Z") ? r.sla_due_at : r.sla_due_at + "Z").getTime();
  const h = (due - Date.now()) / 3600000;
  if (h < 0) return { label: `${fmtHours(-h)} late`, tone: "late" };
  return { label: `Due in ${fmtHours(h)}`, tone: h < 24 ? "soon" : "ok" };
}

function fmtHours(h) {
  if (h < 1) return `${Math.max(1, Math.round(h * 60))}m`;
  if (h < 48) return `${Math.round(h)}h`;
  return `${Math.round(h / 24)}d`;
}

/** Highlight the words the triage step relied on, so a coordinator can verify at a glance. */
export function Highlighted({ text, patientName, specialty }) {
  const terms = [];
  if (patientName) terms.push(...patientName.split(" ").filter((w) => w.length > 1).map((w) => ({ w, k: "pt" })));
  if (specialty) (SPECIALTY_WORDS[specialty] || []).forEach((w) => terms.push({ w, k: "sp" }));
  URGENT_WORDS.forEach((w) => terms.push({ w, k: "urg" }));
  if (!terms.length) return text;
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`\\b(${terms.map((t) => esc(t.w)).join("|")})`, "gi");
  return text.split(re).map((part, i) => {
    const t = terms.find((x) => x.w.toLowerCase() === part.toLowerCase());
    return t ? <mark key={i} className={`hl hl-${t.k}`}>{part}</mark> : <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

export function Kbd({ children }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function SourceTag({ source }) {
  return <span className={`source source-${source}`}>{SOURCE_LABEL[source] || source}</span>;
}

export function UrgencyTag({ urgency }) {
  if (!urgency || urgency === "Routine") return null;
  return <span className={`urgency urgency-${urgency.toLowerCase()}`}>{urgency}</span>;
}

// ------------------------------------------------------------ toasts

const ToastCtx = createContext(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const push = useCallback((text, tone = "ok", action) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((t) => [...t.slice(-3), { id, text, tone, action }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), action ? 7000 : 3800);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.tone}`}>
            <span>{t.text}</span>
            {t.action && <button onClick={t.action.run}>{t.action.label}</button>}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export async function copyText(text, toast) {
  try {
    await navigator.clipboard.writeText(text);
    toast?.("Copied to clipboard");
  } catch {
    toast?.("Copy failed. Select the text and copy it manually.", "warn");
  }
}

// ------------------------------------------------------------ client branding

function mix(hex, other, t) {
  const a = hex.match(/\w\w/g).map((x) => parseInt(x, 16));
  const b = other.match(/\w\w/g).map((x) => parseInt(x, 16));
  return "#" + a.map((v, i) => Math.round(v + (b[i] - v) * t).toString(16).padStart(2, "0")).join("");
}

/** Apply a client's brand colour to buttons, links and highlights everywhere. */
export function applyBrand(hex) {
  if (!/^#[0-9a-fA-F]{6}$/.test(hex || "")) return;
  const root = document.documentElement.style;
  root.setProperty("--action", hex);
  root.setProperty("--action-hover", mix(hex, "#000000", 0.18));
  root.setProperty("--action-tint", mix(hex, "#ffffff", 0.88));
}

export function fileSize(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

// ------------------------------------------------------------ icons (stroke, 20px)

const PATHS = {
  home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  inbox: "M3 13h5l2 3h4l2-3h5M5 5h14l2 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6z",
  referrals: "M4 6h10M4 12h16M4 18h12M18 4l3 2-3 2",
  providers: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
  sources: "M12 3v12m0 0 4-4m-4 4-4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  report: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zM19 11a7 7 0 0 1-14 0M12 18v3",
  send: "M4 12 20 4l-6 16-3-7z",
  speaker: "M11 5 6 9H3v6h3l5 4zM16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12",
  speakerOff: "M11 5 6 9H3v6h3l5 4zM17 9l4 6M21 9l-4 6",
  chat: "M4 5h16v11H9l-5 4z",
  plus: "M12 5v14M5 12h14",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  phone: "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a1 1 0 0 1-1 1A16 16 0 0 1 4 5a1 1 0 0 1 1-1z",
  upload: "M12 16V4m0 0-4 4m4-4 4 4M4 20h16",
  check: "M5 12l5 5L20 7",
  alert: "M12 8v5M12 16.5v.5M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  close: "M6 6l12 12M18 6 6 18",
};

export function Icon({ name, size = 20, ...rest }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...rest}>
      <path d={PATHS[name] || ""} />
    </svg>
  );
}
