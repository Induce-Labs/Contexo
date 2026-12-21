/**
 * Helpers for post-auth redirects used by the web app and extension bridge.
 */

const DEFAULT_POST_AUTH_PATH = "/recents";

/** Allow only same-origin relative paths (no protocol-relative or open redirects). */
export function safeInternalPath(value: string | null | undefined): string {
  if (!value) {
    return DEFAULT_POST_AUTH_PATH;
  }
  const trimmed = value.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\") || /[\t\r\n]/.test(trimmed)) {
    return DEFAULT_POST_AUTH_PATH;
  }
  return trimmed;
}

export function verifyEmailPath(next: string): string {
  return `/auth/verify-email?next=${encodeURIComponent(safeInternalPath(next))}`;
}

export function dashboardSignInPath(next: string): string {
  const destination = safeInternalPath(next);
  return destination.startsWith("/auth/")
    ? destination
    : `/auth/dashboard-signed-in?next=${encodeURIComponent(destination)}`;
}
