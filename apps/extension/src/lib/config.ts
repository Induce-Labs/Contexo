const DEFAULT_WEB_APP_ORIGIN = "http://localhost:3000";
const DEFAULT_API_BASE_URL = "http://localhost:8000/api/v1";

export function getWebAppOrigin(): string {
  const value = import.meta.env.VITE_WEB_APP_ORIGIN;
  if (typeof value === "string" && value.trim().length > 0) {
    return value.replace(/\/$/, "");
  }
  return DEFAULT_WEB_APP_ORIGIN;
}

export function getApiBaseUrl(): string {
  const value = import.meta.env.VITE_API_BASE_URL;
  if (typeof value === "string" && value.trim().length > 0) {
    return value.replace(/\/$/, "");
  }
  return DEFAULT_API_BASE_URL;
}
