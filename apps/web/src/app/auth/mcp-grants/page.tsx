"use client";

import { useEffect, useState } from "react";
import { apiGet, apiPost, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Grant = { client_id: string; space_ids: string[]; all_spaces: boolean; revoked_at: string | null };
type GrantAction = "allow-all" | "revoke" | { removeSpace: string };

const chatGptClientId = "https://chatgpt.com/oauth/client.json";

export default function McpGrants() {
  const [grants, setGrants] = useState<Grant[]>([]);
  const [spaces, setSpaces] = useState<SpaceResponse[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState<string | null>(null);

  function refresh() {
    return getAccessJwt().then(accessToken => Promise.all([
      apiGet<{ items: Grant[] }>("/mcp-oauth-grants", { accessToken }),
      apiGet<{ items: SpaceResponse[] }>("/spaces", { accessToken }),
    ])).then(([grants, available]) => {
      setGrants(grants.items);
      setSpaces(available.items);
    });
  }

  useEffect(() => {
    void refresh().catch(() => setError("Sign in to manage your MCP grants.")).finally(() => setLoading(false));
  }, []);

  async function update(grant: Grant, action: GrantAction) {
    setPending(grant.client_id);
    setError("");
    try {
      const accessToken = await getAccessJwt();
      const remaining = typeof action === "object" ? grant.space_ids.filter(id => id !== action.removeSpace) : [];
      if (action === "allow-all") {
        await apiPost("/mcp-oauth-grants", { client_id: grant.client_id, all_spaces: true }, { accessToken });
      } else if (remaining.length) {
        await apiPost("/mcp-oauth-grants", { client_id: grant.client_id, space_ids: remaining }, { accessToken });
      } else {
        await apiPost("/mcp-oauth-grants/revoke", { client_id: grant.client_id }, { accessToken });
      }
      await refresh();
    } catch { setError("Could not update the grant. Please retry."); }
    finally { setPending(null); }
  }

  return <main className="mx-auto max-w-xl px-6 py-12">
    <h1 className="text-2xl font-semibold">Connected MCP clients</h1>
    {error && <p role="alert" className="mt-3 text-[var(--danger)]">{error}</p>}
    {loading ? <p className="mt-4 text-muted">Loading grants…</p> : grants.length === 0 && !error && <p className="mt-4 text-muted">No connected MCP clients.</p>}
    <div className="mt-6 space-y-4">
      {grants.map(grant => <section key={grant.client_id} className="rounded-xl border border-border p-4">
        <h2 className="break-all font-semibold">{grant.client_id}</h2>
        {grant.revoked_at ? <p className="mt-2 text-muted">Revoked</p> : <>
          {grant.all_spaces ? <p className="mt-3 text-sm text-muted">All current and future Spaces</p> : <ul className="mt-3 space-y-2">{grant.space_ids.map(id => <li key={id} className="flex items-center justify-between gap-4">
            <span>{spaces.find(space => space.id === id)?.name ?? "Unavailable Space"}</span>
            <button disabled={pending !== null} onClick={() => void update(grant,{ removeSpace: id })} className="text-sm underline">Remove</button>
          </li>)}</ul>}
          {grant.client_id === chatGptClientId && !grant.all_spaces && <div className="mt-4">
            <p className="text-sm text-muted">Give ChatGPT read access to all current and future Spaces you own.</p>
            <button disabled={pending !== null} onClick={() => void update(grant,"allow-all")} className="mt-2 rounded-full bg-ink px-4 py-2 text-on-ink">Allow ChatGPT to read all Spaces</button>
          </div>}
          <button disabled={pending !== null} onClick={() => void update(grant,"revoke")} className="mt-4 rounded-full border border-border px-4 py-2">Revoke client</button>
        </>}
      </section>)}
    </div>
  </main>;
}
