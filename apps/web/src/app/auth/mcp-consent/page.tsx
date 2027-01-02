"use client";

import { useEffect, useState } from "react";
import { authClient, usesAuthPrototype } from "@/lib/auth/client";
import { signedOAuthQuery } from "@/lib/auth/signed-oauth-query";
import { getAccessJwt } from "@/lib/auth/access-token";
import { apiGet, apiPost, getApiBaseUrl } from "@/lib/api";
import { coliftClientId } from "@/lib/auth/colift-client";
import { consentWithGrant, GrantNotRevokedError, prepareMcpGrant, type GrantApi, type PreparedGrant } from "@/lib/auth/mcp-grant";

const publishedClientRedirects = new Map([
  ["https://chatgpt.com/oauth/client.json", "https://chatgpt.com/connector_platform_oauth_redirect"],
  ["https://claude.ai/oauth/mcp-oauth-client-metadata", "https://claude.ai/api/mcp/auth_callback"],
  ["https://claude.ai/oauth/mcp-oauth-client-metadata/confidential_client", "https://claude.ai/api/mcp/auth_callback"],
]);

const grants: GrantApi = {
  get: async (path) => apiGet(path, { accessToken: await getAccessJwt() }),
  post: async (path, body) => apiPost(path, body, { accessToken: await getAccessJwt() }),
};

export default function McpConsent() {
  const [request, setRequest] = useState<{ clientId: string; name: string; redirect: string; scopes: string } | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    void (async () => {
      const params = new URLSearchParams(window.location.search);
      const clientId = params.get("client_id");
      // coLift asks for the REST API; AI apps ask for the MCP server.
      const resource = clientId === coliftClientId
        ? getApiBaseUrl()
        : getApiBaseUrl().replace(/\/api\/v1$/, "/knowledge/mcp");
      if (!clientId || params.get("resource") !== resource) throw new Error("Invalid authorization request.");
      const redirectUri = params.get("redirect_uri") ?? "";
      const redirect = new URL(redirectUri);
      const { data, error } = await authClient.oauth2.publicClient({ query: { client_id: clientId } });
      if (error || !data) throw new Error("The requesting OAuth client could not be verified.");
      // Neon public client metadata can omit redirect URIs. Use exact published pairs
      // in that case. Neon still validates the signed authorization request on consent.
      // coLift's redirect is registered in the database, and the server checks it when signing the request.
      const redirectAllowed = data.redirect_uris?.length
        ? data.redirect_uris.includes(redirect.href)
        : clientId === coliftClientId || publishedClientRedirects.get(clientId) === redirectUri;
      if (!redirectAllowed) throw new Error("The client's redirect URL is unavailable.");
      setRequest({ clientId, name: data.client_name || clientId, redirect: redirect.host, scopes: params.get("scope") ?? "" });
    })().catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load authorization request."));
  }, []);

  async function decide(accept: boolean) {
    if (!request || pending) return;
    setPending(true);
    setError("");
    try {
      // An AI app also needs its MCP grant. coLift reads and writes as the user, so it has none.
      let grant: PreparedGrant | null = accept && request.clientId !== coliftClientId
        ? await prepareMcpGrant(request.clientId, grants)
        : null;
      // The managed sign-in leaves the page as soon as it answers, so nothing can follow it there:
      // an earlier grant stays as it is.
      if (grant && !usesAuthPrototype) grant = { ...grant, commit: async () => {} };
      const destination = await consentWithGrant(grant, async () => {
        if (usesAuthPrototype) {
          return fetch("/api/auth-prototype/oauth2/consent", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ accept, oauth_query: signedOAuthQuery(window.location.search) }),
          });
        }
        const result = await authClient.oauth2.consent({ accept });
        return { ok: !result.error, json: async () => result.data };
      });
      if (destination && usesAuthPrototype) window.location.assign(destination);
      else if (usesAuthPrototype) setError("Your choice was saved, but we could not return you to the app. Start the connection again from the app.");
    } catch (err) {
      if (err instanceof GrantNotRevokedError) {
        setError("Authorization failed. Check this app's access in Contexo before retrying.");
        return;
      }
      setError(err instanceof Error ? err.message : "Authorization failed.");
    } finally {
      setPending(false);
    }
  }

  return <main className="mx-auto max-w-lg px-6 py-12">
    <h1 className="text-2xl font-semibold">{request?.clientId === coliftClientId ? "Connect coLift" : "Authorize MCP access"}</h1>
    {error && <p role="alert" className="mt-4 text-sm text-[var(--danger)]">{error}</p>}
    {request ? <>
      <p className="mt-4">{request.clientId === coliftClientId
        ? <><strong>coLift</strong> is requesting to read, save, change and delete your saved items and Collections, and to manage which AI apps can read them.</>
        : <><strong>{request.name}</strong> is requesting read access to all your Contexo Collections, including Collections you create later.</>}</p>
      <p className="mt-2 text-sm text-muted break-all">Redirect destination: {request.redirect}</p>
      <p className="mt-1 text-sm text-muted">Requested identity permissions: {request.scopes}</p>
      <div className="mt-6 flex gap-3">
        <button disabled={pending} onClick={() => void decide(true)} className="rounded-full bg-ink px-5 py-3 font-semibold text-on-ink disabled:opacity-50">{request.clientId === coliftClientId ? "Allow" : "Allow read access"}</button>
        <button disabled={pending} onClick={() => void decide(false)} className="rounded-full border border-border px-5 py-3">Deny</button>
      </div>
    </> : !error && <p className="mt-4 text-muted">Loading the authorization request…</p>}
  </main>;
}
