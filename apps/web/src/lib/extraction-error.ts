/** Plain sentences for the failure codes the extraction workers store (db/migrations/055). */
const MESSAGES: Record<string, string> = {
  scoped_extraction_failed: "This file could not be read. It may be damaged, password-protected or contain no readable text.",
  storage_download_failed: "The saved file could not be downloaded.",
  storage_integrity_failed: "The saved file does not match the original upload. Try uploading it again.",
  provider_request_failed: "The page could not be read.",
  provider_or_input_unavailable: "This item cannot be read right now.",
  provider_rate_limited: "Too many pages were requested at once. Try again in a few minutes.",
  provider_timeout: "The page took too long to respond.",
  provider_fetch_failed: "The page could not be opened.",
  unsupported_source: "This page is unavailable or cannot be read.",
  lease_expired: "Reading this item took too long and was stopped.",
  no_space_membership: "Reading stopped because the item was removed from its Collection.",
};

/** Messages that are already sentences are kept; a code without its own sentence gets a general one. */
export function extractionErrorMessage(error: string): string {
  return MESSAGES[error] ?? (/^[a-z0-9]+(_[a-z0-9]+)+$/.test(error) ? "This item could not be read." : error);
}
