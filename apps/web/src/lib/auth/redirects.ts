/**
 * Helpers for post-auth redirects used by the web app and extension bridge.
 */

const DEFAULT_POST_AUTH_PATH = "/categories";

/** Allow only same-origin relative paths (no protocol-relative or open redirects). */
export function safeInternalPath(value: string | null | undefined): string {
  if (!value) {
    return DEFAULT_POST_AUTH_PATH;
  }
  const trimmed = value.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\")) {
    return DEFAULT_POST_AUTH_PATH;
  }
  return trimmed;
}
