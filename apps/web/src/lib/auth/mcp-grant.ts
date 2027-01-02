/** Approving an AI app's MCP access, with a way back if the rest of the sign-in fails. */
export interface McpGrant {
  client_id: string;
  space_ids: string[] | null;
  all_spaces: boolean;
  revoked_at: string | null;
}

export interface GrantApi {
  get(path: string): Promise<unknown>;
  post(path: string, body: unknown): Promise<unknown>;
}

/**
 * Approves all Collections for an app and returns the undo. A new grant is revoked; a grant the app
 * already had gets its earlier access back, so a failed re-approval neither disconnects nor widens it.
 */
export async function approveMcpGrant(clientId: string, api: GrantApi): Promise<() => Promise<void>> {
  const { items } = (await api.get("/mcp-oauth-grants")) as { items: McpGrant[] };
  const previous = items.find((grant) => grant.client_id === clientId && !grant.revoked_at);
  // A grant can still list deleted Collections, and approving one of those is refused.
  let earlier: string[] = [];
  if (previous && !previous.all_spaces && previous.space_ids?.length) {
    const existing = new Set(((await api.get("/spaces")) as { items: { id: string }[] }).items.map((space) => space.id));
    earlier = previous.space_ids.filter((id) => existing.has(id));
  }
  await api.post("/mcp-oauth-grants", { client_id: clientId, all_spaces: true });
  return async () => {
    if (previous?.all_spaces) return;
    if (earlier.length) {
      await api.post("/mcp-oauth-grants", { client_id: clientId, space_ids: earlier });
    } else {
      await api.post("/mcp-oauth-grants/revoke", { client_id: clientId });
    }
  };
}
