"use client";

import { useEffect, useState } from "react";
import { authClient } from "@/lib/auth/client";
import { getAccessJwt } from "@/lib/auth/access-token";
import { apiGet, apiPost, getApiBaseUrl, type SpaceResponse } from "@/lib/api";

const publishedClientRedirects = new Map([
  ["https://chatgpt.com/oauth/client.json", "https://chatgpt.com/connector_platform_oauth_redirect"],
  ["https://claude.ai/oauth/mcp-oauth-client-metadata", "https://claude.ai/api/mcp/auth_callback"],
  ["https://claude.ai/oauth/mcp-oauth-client-metadata/confidential_client", "https://claude.ai/api/mcp/auth_callback"],
]);

export default function McpConsent() {
  const [request, setRequest] = useState<{ clientId: string; name: string; redirect: string; scopes: string } | null>(null);
  const [spaces, setSpaces] = useState<SpaceResponse[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    void (async () => {
      const params = new URLSearchParams(window.location.search);
      const clientId = params.get("client_id");
      const resource = getApiBaseUrl().replace(/\/api\/v1$/, "/knowledge/mcp");
      if (!clientId || params.get("resource") !== resource) throw new Error("Invalid MCP authorization request.");
      const redirectUri = params.get("redirect_uri") ?? "";
      const redirect = new URL(redirectUri);
      const { data, error } = await authClient.oauth2.publicClient({ query: { client_id: clientId } });
      if (error || !data) throw new Error("The requesting OAuth client could not be verified.");
      // Neon public client metadata can omit redirect URIs. Use exact published pairs
      // in that case. Neon still validates the signed authorization request on consent.
      const redirectAllowed = data.redirect_uris?.length
        ? data.redirect_uris.includes(redirect.href)
        : publishedClientRedirects.get(clientId) === redirectUri;
      if (!redirectAllowed) throw new Error("The client's redirect URL is unavailable.");
      const token = await getAccessJwt();
      const available = await apiGet<{ items: SpaceResponse[] }>("/spaces", { accessToken: token });
      setSpaces(available.items);
      setRequest({ clientId, name: data.client_name || clientId, redirect: redirect.host, scopes: params.get("scope") ?? "" });
    })().catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load authorization request."));
  }, []);

  async function decide(accept: boolean) {
    if (!request || (accept && selected.length === 0)) return;
    setPending(true);
    setError("");
    let saved = false;
    try {
      if (accept) {
        await apiPost("/mcp-oauth-grants", { client_id: request.clientId, space_ids: selected }, { accessToken: await getAccessJwt() });
        saved = true;
      }
      const result = await authClient.oauth2.consent({ accept });
      if (result.error) throw new Error("Authorization could not be completed. Restart the connection.");
    } catch (err) {
      if (saved) {
        try { await apiPost("/mcp-oauth-grants/revoke", { client_id: request.clientId }, { accessToken: await getAccessJwt() }); }
        catch { setError("Authorization failed. Revoke the client grant in Contexo before retrying."); return; }
      }
      setError(err instanceof Error ? err.message : "Authorization failed.");
    } finally {
      setPending(false);
    }
  }

  return <main className="mx-auto max-w-lg px-6 py-12">
    <h1 className="text-2xl font-semibold">Authorize MCP access</h1>
    {error && <p role="alert" className="mt-4 text-sm text-[var(--danger)]">{error}</p>}
    {request ? <>
      <p className="mt-4"><strong>{request.name}</strong> is requesting read access to your Contexo Spaces.</p>
      <p className="mt-2 text-sm text-muted break-all">Redirect destination: {request.redirect}</p>
      <p className="mt-1 text-sm text-muted">Requested identity permissions: {request.scopes}</p>
      <fieldset className="mt-6 space-y-3">
        <legend className="mb-3 font-semibold">Choose Spaces</legend>
        {spaces.length === 0 && <p className="text-muted">There are no Spaces available.</p>}
        {spaces.map(space => <label key={space.id} className="flex items-center gap-3 rounded-lg border border-border p-3">
          <input type="checkbox" checked={selected.includes(space.id)} onChange={event => setSelected(previous => event.target.checked ? [...previous, space.id] : previous.filter(id => id !== space.id))} />
          {space.name}
        </label>)}
      </fieldset>
      <div className="mt-6 flex gap-3">
        <button disabled={pending || selected.length === 0} onClick={() => void decide(true)} className="rounded-full bg-ink px-5 py-3 font-semibold text-on-ink disabled:opacity-50">Allow selected Spaces</button>
        <button disabled={pending} onClick={() => void decide(false)} className="rounded-full border border-border px-5 py-3">Deny</button>
      </div>
    </> : !error && <p className="mt-4 text-muted">Loading the authorization request…</p>}
  </main>;
}
