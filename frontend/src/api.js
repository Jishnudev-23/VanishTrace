// Thin client for the local API. Errors carry the server's message and reason code.
export class ApiError extends Error {
  constructor(status, detail, reason) {
    super(detail);
    this.status = status;
    this.reason = reason;
  }
}

async function call(method, path, body) {
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? "Check the fields and try again."
      : data.detail || `Request failed (${res.status})`;
    throw new ApiError(res.status, detail, data.reason);
  }
  return data;
}

export const api = {
  status: () => call("GET", "/api/status"),
  me: () => call("GET", "/api/me"),
  requestCode: (email) => call("POST", "/api/auth/request-code", { email }),
  verify: (email, code) => call("POST", "/api/auth/verify", { email, code }),
  logout: () => call("POST", "/api/auth/logout"),
  consents: () => call("GET", "/api/consents"),
  requestConsent: (target_email, usernames) =>
    call("POST", "/api/consents", { target_email, usernames }),
  confirmConsent: (id, code) => call("POST", `/api/consents/${id}/confirm`, { code }),
  revokeConsent: (id) => call("POST", `/api/consents/${id}/revoke`),
  startScan: (body) => call("POST", "/api/scans", body),
  scans: () => call("GET", "/api/scans"),
  scan: (id) => call("GET", `/api/scans/${id}`),
  confirmFinding: (id, decision) => call("POST", `/api/findings/${id}/confirmation`, { decision }),
  audit: () => call("GET", "/api/audit"),
  eraseLocal: () => call("GET", "/api/erase/local"),
  previewLocal: (selections, temp) =>
    call("POST", "/api/erase/local/preview", { selections, temp }),
  previewMetadata: (finding_ids, file_paths) =>
    call("POST", "/api/erase/metadata/preview", { finding_ids, file_paths }),
  runErase: (id, body) => call("POST", `/api/erase/jobs/${id}/run`, body),
  eraseAccounts: () => call("GET", "/api/erase/accounts"),
  accountStep: (id, step, done) =>
    call("POST", `/api/erase/accounts/${id}/steps`, { step, done }),
  guides: () => call("GET", "/api/guides"),
  securityStep: (step, done) => call("POST", "/api/guides/security", { step, done }),
  laws: () => call("GET", "/api/full/laws"),
  draftRequest: (body) => call("POST", "/api/full/requests/draft", body),
  saveRequest: (body) => call("POST", "/api/full/requests", body),
  requests: () => call("GET", "/api/full/requests"),
  requestStatus: (id, status) => call("POST", `/api/full/requests/${id}/status`, { status }),
  brokers: () => call("GET", "/api/full/brokers"),
  addBroker: (name, url) => call("POST", "/api/full/brokers", { name, url }),
  brokerStatus: (id, status) => call("POST", `/api/full/brokers/${id}/status`, { status }),
  previewFiles: (paths, overwrite) => call("POST", "/api/full/files/preview", { paths, overwrite }),
  devices: () => call("GET", "/api/full/devices"),
  selfDeletePreview: () => call("GET", "/api/full/self-delete"),
  selfDelete: (body) => call("POST", "/api/full/self-delete", body),
  rescan: (id) => call("POST", `/api/scans/${id}/rescan`),
  schedules: () => call("GET", "/api/schedules"),
  setSchedule: (scanId, days) => call("POST", "/api/schedules", { scan_id: scanId, interval_days: days }),
  pauseSchedule: (id, paused) => call("POST", `/api/schedules/${id}/pause`, { paused }),
  deleteSchedule: (id) => call("DELETE", `/api/schedules/${id}`),
  assistantStatus: () => call("GET", "/api/assistant/status"),
  assistantChat: (message, history, style, use_cloud = false, ask_model = false) =>
    call("POST", "/api/assistant/chat", { message, history, style, use_cloud, ask_model }),
  emailSetup: () => call("GET", "/api/setup/email"),
  saveEmailSetup: (f) => call("POST", "/api/setup/email", f),
  desktop: () => call("GET", "/api/desktop"),
  saveDesktop: (background, notify, startup) =>
    call("POST", "/api/desktop", { background, notify, startup }),
  checkUpdates: () => call("POST", "/api/updates/check"),
  testNotification: () => call("POST", "/api/desktop/test"),
  testEmail: () => call("POST", "/api/setup/email/test"),
  devicesGuide: () => call("GET", "/api/devices/guide"),
  deviceStep: (step, done) => call("POST", "/api/devices/checklist", { step, done }),
  domains: () => call("GET", "/api/domains"),
  addDomain: (name) => call("POST", "/api/domains", { name }),
  verifyDomain: (id) => call("POST", `/api/domains/${id}/verify`),
  scanDomain: (id, urls) => call("POST", `/api/domains/${id}/scans`, { urls }),
  domainScan: (id) => call("GET", `/api/domains/scans/${id}`),
  reports: () => call("GET", "/api/reports"),
  createReport: (scan_id, kind, explain) => call("POST", "/api/reports", { scan_id, kind, explain }),
  shareReport: (id, recipient) =>
    call("POST", `/api/reports/${id}/share`, { recipient, confirm: true }),
  deleteReport: (id) => call("DELETE", `/api/reports/${id}`),
  assistantCloud: (enabled, notice_version) =>
    call("POST", "/api/assistant/cloud", { enabled, notice_version }),
  cases: () => call("GET", "/api/verify/cases"),
  report: (id) => call("GET", `/api/verify/report/${id}`),
  importForensic: async (text) => {
    const res = await fetch("/api/verify/forensic", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: text,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new ApiError(res.status, data.detail || "Import failed", data.reason);
    return data;
  },
};
