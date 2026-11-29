import { useEffect, useState } from "react";

import { checkApiHealth, fetchMe, type MeResponse } from "../lib/api";

type Status = { kind: "idle" | "ok" | "error"; message: string };
const TOKEN_STORAGE_KEY = "contexo_access_token";

export function Popup() {
  const [status, setStatus] = useState<Status>({ kind: "idle", message: "" });
  const [tokenInput, setTokenInput] = useState("");
  const [connectedUser, setConnectedUser] = useState<MeResponse | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    async function loadStoredToken(): Promise<void> {
      const result = await chrome.storage.local.get(TOKEN_STORAGE_KEY);
      const token = result[TOKEN_STORAGE_KEY];
      if (typeof token !== "string" || token.length === 0) {
        return;
      }
      setBusy(true);
      try {
        const me = await fetchMe(token);
        setConnectedUser(me);
        setStatus({
          kind: "ok",
          message: `Connected as ${me.email ?? me.user_id}`,
        });
      } catch {
        await chrome.storage.local.remove(TOKEN_STORAGE_KEY);
        setConnectedUser(null);
        setStatus({
          kind: "error",
          message: "Stored session expired. Paste a new access token to reconnect.",
        });
      } finally {
        setBusy(false);
      }
    }
    void loadStoredToken();
  }, []);

  async function onConnectAccount() {
    const token = tokenInput.trim();
    if (!token) {
      setStatus({ kind: "error", message: "Paste an access token from the web app first." });
      return;
    }
    setBusy(true);
    setStatus({ kind: "idle", message: "" });
    try {
      const me = await fetchMe(token);
      await chrome.storage.local.set({ [TOKEN_STORAGE_KEY]: token });
      setConnectedUser(me);
      setTokenInput("");
      setStatus({
        kind: "ok",
        message: `Connected as ${me.email ?? me.user_id}`,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Account connection failed";
      setStatus({ kind: "error", message });
    } finally {
      setBusy(false);
    }
  }

  async function onDisconnectAccount() {
    setBusy(true);
    await chrome.storage.local.remove(TOKEN_STORAGE_KEY);
    setConnectedUser(null);
    setStatus({ kind: "ok", message: "Disconnected from Contexo account." });
    setBusy(false);
  }

  async function onSavePage() {
    const token = (
      await chrome.storage.local.get(TOKEN_STORAGE_KEY)
    )[TOKEN_STORAGE_KEY] as string | undefined;
    if (!token) {
      setStatus({
        kind: "error",
        message: "Connect your account before saving.",
      });
      return;
    }
    setBusy(true);
    setStatus({ kind: "idle", message: "" });
    try {
      await fetchMe(token);
      await checkApiHealth();
      setStatus({
        kind: "ok",
        message: "Connected and API reachable. Capture save endpoint is next.",
      });
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not reach the Contexo API";
      setStatus({ kind: "error", message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="popup">
      <h1 className="brand">Contexo</h1>
      <p className="hint">Connect your Contexo account before saving pages.</p>
      <div className="actions">
        <input
          type="password"
          value={tokenInput}
          onChange={(event) => setTokenInput(event.target.value)}
          disabled={busy || connectedUser !== null}
          placeholder="Paste web access token"
          aria-label="Contexo access token"
        />
        <button
          type="button"
          className="primary"
          disabled={busy || connectedUser !== null}
          onClick={onConnectAccount}
        >
          Connect account
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy || connectedUser === null}
          onClick={onDisconnectAccount}
        >
          Disconnect
        </button>
      </div>
      <p className="hint">Save the current page. Organisation happens later in the dashboard.</p>
      <div className="actions">
        <button type="button" className="primary" disabled={busy || connectedUser === null} onClick={onSavePage}>
          {busy ? "Working…" : "Save page"}
        </button>
        <button type="button" className="secondary" disabled title="Selected-text capture next">
          Save selection
        </button>
      </div>
      <p className={`status ${status.kind === "idle" ? "" : status.kind}`}>{status.message}</p>
    </div>
  );
}
