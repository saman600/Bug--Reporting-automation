import axios from "axios";

// Resolve the backend URL from CRA's process.env with a local dev fallback.
// CRA/webpack's DefinePlugin replaces `process.env.REACT_APP_BACKEND_URL` at
// build time — keep the reference exactly like this, not behind a guard,
// otherwise the substitution can be skipped.
const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "http://127.0.0.1:8000";

export const API = `${BACKEND_URL}/api`;

const TOKEN_KEY = "opsflow_token";
const USER_KEY = "opsflow_user";

export const auth = {
  getToken: () => localStorage.getItem(TOKEN_KEY),
  setToken: (t) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
  getUser: () => {
    const u = localStorage.getItem(USER_KEY);
    return u ? JSON.parse(u) : null;
  },
  setUser: (u) => localStorage.setItem(USER_KEY, JSON.stringify(u)),
};

const client = axios.create({ baseURL: API });
client.interceptors.request.use((config) => {
  const t = auth.getToken();
  if (t) config.headers.Authorization = `Bearer ${t}`;
  return config;
});
client.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err?.response?.status === 401) {
      auth.clear();
      if (window.location.pathname !== "/login") {
        window.location.href = "/login";
      }
    }
    return Promise.reject(err);
  }
);

export default client;
