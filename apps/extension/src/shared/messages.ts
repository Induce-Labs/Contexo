export const TOKEN_STORAGE_KEY = "contexo_access_token";
export const USER_STORAGE_KEY = "contexo_connected_user";
export const AUTH_REQUEST_STORAGE_KEY = "contexo_auth_request";

export type PageCapturePayload = {
  title: string;
  sourceUrl: string;
  selectedText: string;
  /** Best title from Open Graph / site DOM when available. */
  enrichedTitle?: string | null;
  /** Preview / avatar / cover image URL (http(s) only). */
  previewImageUrl?: string | null;
  /** Site favicon / apple-touch-icon (http(s) only). Used when a page has no preview image. */
  faviconUrl?: string | null;
  /** Tweet / status body when capturing an X status page. */
  pageText?: string | null;
  /** Detected enricher used by the content script (for logging). */
  enricher?: string | null;
};

export type ConnectedUser = {
  user_id: string;
  email: string | null;
  name: string | null;
};

export type ExtensionAuthMessage =
  | { type: "EXTENSION_DASHBOARD_AUTH"; accessToken: string }
  | { type: "EXTENSION_CONFIRM_SIGN_OUT"; requestId: string }
  | { type: "EXTENSION_AUTH"; accessToken: string; requestId: string }
  | { type: "EXTENSION_AUTH_FAILED"; error: string; requestId: string };

export type InstagramTargetPayload = {
  mediaUrl: string | null;
  imageUrl: string | null;
  kind: "reel" | "post" | null;
};

export type ExtensionRequest =
  | { type: "DASHBOARD_SIGNED_OUT" }
  | { type: "GET_PAGE_CAPTURE" }
  | { type: "GET_LAST_CONTEXT_IMAGE" }
  | { type: "GET_LAST_YOUTUBE_URL" }
  | { type: "GET_LAST_INSTAGRAM_TARGET" }
  | { type: "SET_INSTAGRAM_MENU"; mode: "image" | "link" }
  | { type: "ENSURE_CAPTURE" }
  | { type: "SAVE_PAGE" }
  | { type: "SAVE_SELECTION" }
  | { type: "SAVE_LINK"; sourceUrl: string; title?: string; avatarUrl?: string }
  | { type: "SAVE_IMAGE"; sourceUrl: string; title?: string }
  | { type: "SAVE_TEXT"; sourceUrl: string; title?: string; extractedText: string }
  | { type: "SIGN_IN" }
  | { type: "SIGN_OUT" }
  | { type: "OPEN_DASHBOARD" }
  | { type: "GET_AUTH_STATE" };

export type ExtensionResponse =
  | { ok: true; data: PageCapturePayload }
  | { ok: true; imageUrl: string | null }
  | { ok: true; youtubeUrl: string | null; youtubeTitle: string | null }
  | {
      ok: true;
      instagramMediaUrl: string | null;
      instagramImageUrl: string | null;
      instagramKind: "reel" | "post" | "profile" | null;
      instagramTitle: string | null;
    }
  | { ok: true; message: string }
  | { ok: true; user: ConnectedUser | null }
  | { ok: false; error: string };
