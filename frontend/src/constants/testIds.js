// Centralised data-testid constants
export const LOGIN = {
  emailInput: "login-email-input",
  passwordInput: "login-password-input",
  submitBtn: "login-submit-button",
  errorMsg: "login-error-message",
};

export const DASH = {
  root: "dashboard-root",
  brand: "dashboard-brand",
  logoutBtn: "dashboard-logout-button",
  statusCard: (key) => `system-status-card-${key}`,
  statKpiTotal: "kpi-total-resolutions",
  statKpiSuccess: "kpi-success-rate",
  statKpiToday: "kpi-today",
  statKpiRunning: "kpi-running",
  recentTable: "recent-resolutions-table",
  recentRow: (id) => `recent-row-${id}`,
  sopActive: (key) => `sop-active-${key}`,
  sopFuture: (key) => `sop-future-${key}`,
  simulateInput: "simulate-text-input",
  simulateRunBtn: "simulate-run-button",
  simulateReset: "simulate-reset-button",
  slackPanel: "slack-mock-panel",
  slackStep: (idx) => `slack-step-${idx}`,
  reportBlock: "slack-resolution-report",
  detailDialog: "resolution-detail-dialog",
};
