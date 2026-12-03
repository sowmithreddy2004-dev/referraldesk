const API_BASE = "/api";

async function handle(res) {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    let detail = body.detail;
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join("; ");
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  listReferrals: () => fetch(`${API_BASE}/referrals`).then(handle),
  getReferral: (id) => fetch(`${API_BASE}/referrals/${id}`).then(handle),
  listPatients: () => fetch(`${API_BASE}/patients`).then(handle),

  createReferral: (payload) =>
    fetch(`${API_BASE}/referrals`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),

  updateStatus: (id, status) =>
    fetch(`${API_BASE}/referrals/${id}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }).then(handle),

  uploadDocument: (id, file) => {
    const formData = new FormData();
    formData.append("file", file);
    return fetch(`${API_BASE}/referrals/${id}/documents`, {
      method: "POST",
      body: formData,
    }).then(handle);
  },

  fetchFromEhr: (ehrPatientId) =>
    fetch(`${API_BASE}/ehr/patients/${ehrPatientId}`).then(handle),

  simulateBurst: (count) =>
    fetch(`${API_BASE}/demo/simulate-burst?count=${count}`, { method: "POST" }).then(handle),

  // ---- inbox, AI, chat ----
  listInbox: () => fetch(`${API_BASE}/inbox`).then(handle),
  simulateIntake: (count = 6) =>
    fetch(`${API_BASE}/inbox/simulate?count=${count}`, { method: "POST" }).then(handle),
  approveInbox: (id, overrides = {}) =>
    fetch(`${API_BASE}/inbox/${id}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(overrides),
    }).then(handle),
  dismissInbox: (id) => fetch(`${API_BASE}/inbox/${id}/dismiss`, { method: "POST" }).then(handle),
  importCsv: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(`${API_BASE}/inbox/import-csv`, { method: "POST", body: fd }).then(handle);
  },
  chat: (message, history) =>
    fetch(`${API_BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history }),
    }).then(handle),
  aiStatus: () => fetch(`${API_BASE}/ai/status`).then(handle),
  matchExplanation: (id) => fetch(`${API_BASE}/referrals/${id}/match-explanation`).then(handle),

  // ---- outside intake ----
  intakeConfig: () => fetch(`${API_BASE}/public/intake-config`).then(handle),
  submitPublicReferral: (payload) =>
    fetch(`${API_BASE}/public/referrals`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),
  track: (code) => fetch(`${API_BASE}/public/track/${encodeURIComponent(code)}`).then(handle),
  intakeSummary: () => fetch(`${API_BASE}/intake/summary`).then(handle),
  listPartners: () => fetch(`${API_BASE}/partners`).then(handle),
  createPartner: (payload) =>
    fetch(`${API_BASE}/partners`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handle),
  rotatePartnerKey: (id) => fetch(`${API_BASE}/partners/${id}/rotate-key`, { method: "POST" }).then(handle),
  updatePartner: (id, patch) =>
    fetch(`${API_BASE}/partners/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).then(handle),
};
