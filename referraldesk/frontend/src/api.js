const API_BASE = "/api";

async function handle(res) {
  if (res.status === 401 && !res.url.includes("/auth/")) {
    window.dispatchEvent(new Event("rd:signed-out"));
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    let detail = body.detail;
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join("; ");
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.json();
}

function post(url, payload) {
  return fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then(handle);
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
  confirmAction: (id) => fetch(`${API_BASE}/chat/actions/${id}/confirm`, { method: "POST" }).then(handle),
  cancelAction: (id) => fetch(`${API_BASE}/chat/actions/${id}/cancel`, { method: "POST" }).then(handle),
  chat: (message, history) =>
    fetch(`${API_BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history }),
    }).then(handle),
  aiStatus: () => fetch(`${API_BASE}/ai/status`).then(handle),
  matchExplanation: (id) => fetch(`${API_BASE}/referrals/${id}/match-explanation`).then(handle),

  createPatient: (payload) => post(`${API_BASE}/patients`, payload),
  insurancePlans: () => fetch(`${API_BASE}/insurance-plans`).then(handle),
  createPatientFromInbox: (id, payload) => post(`${API_BASE}/inbox/${id}/create-patient`, payload),

  // ---- settings, providers, open data ----
  settings: () => fetch(`${API_BASE}/settings`).then(handle),
  saveSettings: (patch) =>
    fetch(`${API_BASE}/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).then(handle),
  atRisk: () => fetch(`${API_BASE}/insights/at-risk`).then(handle),
  summary: (days = 1) => fetch(`${API_BASE}/reports/summary?days=${days}`).then(handle),
  draftForInbox: (id) => post(`${API_BASE}/inbox/${id}/draft-message`, { kind: "missing_info" }),
  draftForReferral: (id, audience) => post(`${API_BASE}/referrals/${id}/draft-message`, { kind: "status_update", audience }),
  sendMessage: (payload) => post(`${API_BASE}/messages/send`, payload),
  rematch: (id) => post(`${API_BASE}/referrals/${id}/rematch`, {}),
  preferences: (patientId) => fetch(`${API_BASE}/patients/${patientId}/preferences`).then(handle),
  savePreferences: (patientId, prefs) =>
    fetch(`${API_BASE}/patients/${patientId}/preferences`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(prefs),
    }).then(handle),
  uploadVoicemail: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(`${API_BASE}/inbox/voicemail`, { method: "POST", body: fd }).then(handle);
  },
  testAi: () => post(`${API_BASE}/settings/test-ai`, {}),
  providerDirectory: () => fetch(`${API_BASE}/provider-directory`).then(handle),
  updateProvider: (id, patch) =>
    fetch(`${API_BASE}/provider-directory/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).then(handle),
  npiSearch: (payload) => post(`${API_BASE}/opendata/npi-search`, payload),
  importProvider: (payload) => post(`${API_BASE}/opendata/import-provider`, payload),
  icd10: (q) => fetch(`${API_BASE}/opendata/icd10?q=${encodeURIComponent(q)}`).then(handle),
  attachmentUrl: (msgId, attId) => `${API_BASE}/inbox/${msgId}/attachments/${attId}`,
  documentUrl: (docId) => `${API_BASE}/documents/${docId}`,
  uploadPublicAttachment: (trackingId, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(`${API_BASE}/public/referrals/${trackingId}/attachments`, { method: "POST", body: fd }).then(handle);
  },

  // ---- sign-in ----
  authState: () => fetch(`${API_BASE}/auth/state`).then(handle),
  setup: (payload) => post(`${API_BASE}/auth/setup`, payload),
  register: (payload) => post(`${API_BASE}/auth/register`, payload),
  login: (email, password) => post(`${API_BASE}/auth/login`, { email, password }),
  logout: () => post(`${API_BASE}/auth/logout`, {}),
  changePassword: (current_password, new_password) => post(`${API_BASE}/auth/password`, { current_password, new_password }),
  listUsers: () => fetch(`${API_BASE}/auth/users`).then(handle),
  addUser: (payload) => post(`${API_BASE}/auth/users`, payload),
  updateUser: (id, patch) =>
    fetch(`${API_BASE}/auth/users/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).then(handle),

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
