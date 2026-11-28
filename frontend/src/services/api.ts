import axios from "axios";

const configuredApiUrl = import.meta.env.VITE_API_BASE_URL?.trim();
export const isApiConfigured = Boolean(configuredApiUrl || import.meta.env.DEV);
export const apiBaseUrl = configuredApiUrl || (import.meta.env.DEV
  ? "http://127.0.0.1:8000"
  : "");

const api = axios.create({
  baseURL: apiBaseUrl,
  timeout: 30000,
});

api.interceptors.request.use(config => {
  const token = sessionStorage.getItem("excel-ai-access-token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(response => response, error => {
  const requestUrl = typeof error?.config?.url === "string" ? error.config.url : "";
  if (error?.response?.status === 401 && !requestUrl.endsWith("/api/auth/login")) {
    clearAuthToken();
    window.dispatchEvent(new Event("excel-ai-auth-expired"));
  }
  return Promise.reject(error);
});

export function clearAuthToken() {
  sessionStorage.removeItem("excel-ai-access-token");
}

export default api;
