import axios from "axios";

// In production the server that delivered the page also serves the API, so every PC on
// the LAN talks to whatever address it opened (e.g. http://192.168.1.50). The backend URL
// setting only applies to the development server (npm start -> http://localhost:8001).
const BACKEND_URL = process.env.NODE_ENV === "development"
  ? (process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "")
  : "";
export const API = `${BACKEND_URL}/api`;

// Absolute ws:// or wss:// address for a path under the API
export function wsUrl(path) {
  const base = BACKEND_URL || window.location.origin;
  return `${base.replace(/^http/, "ws")}/api${path}`;
}

const api = axios.create({ baseURL: API });

// The API authenticates with the Authorization header only (no cookies),
// so other sites cannot make requests on the user's behalf.
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("auth_token");
  if (token) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// An expired or revoked session (e.g. the password was changed on another PC)
// sends the user back to the login screen instead of leaving a half-working page.
api.interceptors.response.use(
  (res) => res,
  (err) => {
    const url = err.config?.url || "";
    if (err.response?.status === 401 && localStorage.getItem("auth_token") && !url.includes("/auth/login")) {
      localStorage.removeItem("auth_token");
      if (window.location.pathname !== "/login") window.location.assign("/login");
    }
    return Promise.reject(err);
  },
);

export function formatErr(detail) {
  if (detail == null) return "Bir hata oluştu. Lütfen tekrar deneyin.";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((e) => (e && typeof e.msg === "string" ? e.msg : JSON.stringify(e)))
      .filter(Boolean)
      .join(" ");
  if (detail && typeof detail.msg === "string") return detail.msg;
  return String(detail);
}

export default api;
