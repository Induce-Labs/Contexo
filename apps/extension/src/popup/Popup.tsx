import { useEffect, useState } from "react";

import {
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
  type ConnectedUser,
  type ExtensionRequest,
  type ExtensionResponse,
} from "../shared/messages";

type Status = { kind: "idle" | "ok" | "error"; message: string };

function isConnectedUser(value: unknown): value is ConnectedUser {
  if (!value || typeof value !== "object") {
    return false;
  }
  const record = value as Record<string, unknown>;
  return typeof record.user_id === "string" && record.user_id.length > 0;
}

async function sendWorkerMessage(message: ExtensionRequest): Promise<ExtensionResponse> {
  return (await chrome.runtime.sendMessage(message)) as ExtensionResponse;
}

function looksLikeRefreshError(message: string): boolean {
  return /refresh session|reconnect/i.test(message);
}

export function Popup() {
  const [status, setStatus] = useState<Status>({ kind: "idle", message: "" });
  const [connectedUser, setConnectedUser] = useState<ConnectedUser | null>(null);
  const [busy, setBusy] = useState(false);
  const [showReconnect, setShowReconnect] = useState(false);

  async function refreshAuthState(options?: { quiet?: boolean }): Promise<void> {
    setBusy(true);
    try {
      const stored = await chrome.storage.local.get([TOKEN_STORAGE_KEY, USER_STORAGE_KEY]);
      const storedUser = isConnectedUser(stored[USER_STORAGE_KEY])
        ? stored[USER_STORAGE_KEY]
        : null;
      const hasToken =
        typeof stored[TOKEN_STORAGE_KEY] === "string" && stored[TOKEN_STORAGE_KEY].length > 0;
      if (storedUser) {
        setConnectedUser(storedUser);
      } else if (hasToken) {
        setConnectedUser({ user_id: "signed-in", email: null, name: null });
      }

      const response = await sendWorkerMessage({ type: "GET_AUTH_STATE" });
      if (!response.ok) {
        if (!options?.quiet) {
          setStatus({ kind: "error", message: response.error });
        }
        return;
      }
      if (!("user" in response)) {
        return;
      }
      if (response.user) {
        setConnectedUser(response.user);
        setShowReconnect(false);
        setStatus({
          kind: "ok",
          message: `Signed in as ${response.user.email ?? response.user.user_id}`,
        });
      } else if (!storedUser && !hasToken) {
        setConnectedUser(null);
        setShowReconnect(false);
        if (!options?.quiet) {
          setStatus({ kind: "idle", message: "" });
        }
      }
    } catch (error) {
      if (!options?.quiet) {
        setStatus({
          kind: "error",
          message: error instanceof Error ? error.message : "Could not load account state",
        });
      }
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void refreshAuthState({ quiet: true });
    // Install selection cache on the active tab so Save selection works even
    // after an extension reload (when content scripts are not yet injected).
    void sendWorkerMessage({ type: "ENSURE_CAPTURE" }).catch(() => {
      // Ignore — save flow has its own scripting fallback.
    });

    const onStorageChanged: Parameters<typeof chrome.storage.onChanged.addListener>[0] = (
      changes,
      area,
    ) => {
      if (area !== "local" || (!changes[TOKEN_STORAGE_KEY] && !changes[USER_STORAGE_KEY])) {
        return;
      }
      void refreshAuthState({ quiet: true });
    };
    chrome.storage.onChanged.addListener(onStorageChanged);
    return () => {
      chrome.storage.onChanged.removeListener(onStorageChanged);
    };
  }, []);

  async function onSignIn() {
    setBusy(true);
    setStatus({ kind: "idle", message: "Opening Contexo sign-in…" });
    try {
      const response = await sendWorkerMessage({ type: "SIGN_IN" });
      if (!response.ok) {
        setStatus({ kind: "error", message: response.error });
        return;
      }
      setStatus({
        kind: "ok",
        message: "message" in response ? response.message : "Complete sign-in in the browser tab.",
      });
    } catch (error) {
      setStatus({
        kind: "error",
        message: error instanceof Error ? error.message : "Sign-in failed",
      });
    } finally {
      setBusy(false);
    }
  }

  async function onReconnect() {
    setShowReconnect(false);
    await onSignIn();
  }

  async function onOpenDashboard() {
    setBusy(true);
    try {
      const response = await sendWorkerMessage({ type: "OPEN_DASHBOARD" });
      if (!response.ok) {
        setStatus({ kind: "error", message: response.error });
      }
    } catch (error) {
      setStatus({
        kind: "error",
        message: error instanceof Error ? error.message : "Could not open dashboard",
      });
    } finally {
      setBusy(false);
    }
  }

  async function onSignOut() {
    setBusy(true);
    try {
      const response = await sendWorkerMessage({ type: "SIGN_OUT" });
      if (!response.ok) {
        setStatus({ kind: "error", message: response.error });
        return;
      }
      setConnectedUser(null);
      setShowReconnect(false);
      setStatus({ kind: "ok", message: "Signed out of Contexo." });
    } catch (error) {
      setStatus({
        kind: "error",
        message: error instanceof Error ? error.message : "Sign-out failed",
      });
    } finally {
      setBusy(false);
    }
  }

  async function onSave(kind: "SAVE_PAGE" | "SAVE_SELECTION") {
    if (!connectedUser) {
      setStatus({ kind: "error", message: "Sign in before saving." });
      return;
    }
    setBusy(true);
    setStatus({ kind: "idle", message: "" });
    try {
      const response = await sendWorkerMessage({ type: kind });
      if (!response.ok) {
        setStatus({ kind: "error", message: response.error });
        setShowReconnect(looksLikeRefreshError(response.error));
        return;
      }
      setShowReconnect(false);
      setStatus({
        kind: "ok",
        message: "message" in response ? response.message : "Added to Contexo",
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Save failed";
      setStatus({ kind: "error", message });
      setShowReconnect(looksLikeRefreshError(message));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="popup">
      <div className="panel">
        <h1 className="brand">
          <img src={chrome.runtime.getURL("icons/icon-48.png")} alt="" width={20} height={20} />
          Contexo
        </h1>
        <p className="lead">
          {connectedUser
            ? "Save from any page, or open your dashboard to organise."
            : "Sign in from the extension to start saving to Contexo."}
        </p>

        <section className="section" aria-label="Account">
          <p className="section-label">Account</p>
          <div className="actions">
            {connectedUser ? (
              <>
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => void onOpenDashboard()}
                >
                  Open dashboard
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void onSignOut()}
                >
                  Sign out
                </button>
                {showReconnect ? (
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => void onReconnect()}
                  >
                    Reconnect
                  </button>
                ) : null}
              </>
            ) : (
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void onSignIn()}
              >
                {busy ? "Working…" : "Sign in"}
              </button>
            )}
          </div>
        </section>

        <section className="section" aria-label="Save">
          <p className="section-label">Save</p>
          <p className="section-hint">
            Save immediately. Organisation happens later in the dashboard.
          </p>
          <div className="actions">
            <button
              type="button"
              className="primary"
              disabled={busy || connectedUser === null}
              onClick={() => void onSave("SAVE_PAGE")}
            >
              Save page
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy || connectedUser === null}
              onClick={() => void onSave("SAVE_SELECTION")}
            >
              Save selection
            </button>
          </div>
        </section>

        <p className={`status ${status.kind === "idle" ? "" : status.kind}`}>{status.message}</p>
      </div>
    </div>
  );
}
