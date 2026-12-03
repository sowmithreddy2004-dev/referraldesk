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
