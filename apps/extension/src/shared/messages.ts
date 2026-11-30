export const TOKEN_STORAGE_KEY = "contexo_access_token";
export const USER_STORAGE_KEY = "contexo_connected_user";

export type PageCapturePayload = {
  title: string;
  sourceUrl: string;
  selectedText: string;
};

export type ConnectedUser = {
  user_id: string;
  email: string | null;
  name: string | null;
};

export type ExtensionAuthMessage =
  | { type: "EXTENSION_AUTH"; accessToken: string }
  | { type: "EXTENSION_AUTH_FAILED"; error: string };

export type ExtensionRequest =
  | { type: "GET_PAGE_CAPTURE" }
  | { type: "GET_LAST_CONTEXT_IMAGE" }
  | { type: "GET_LAST_YOUTUBE_URL" }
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
  | { ok: true; message: string }
  | { ok: true; user: ConnectedUser | null }
  | { ok: false; error: string };
