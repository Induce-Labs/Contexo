/**
 * Approving an AI app's MCP access alongside its OAuth consent.
 *
 * A grant the app already has is never touched until the consent is recorded, so a failure cannot
 * disconnect or widen it. A new grant is made first, so the app can read as soon as it is sent back,
 * and is revoked if the consent is refused.
 */
export interface McpGrant {
  client_id: string;
  revoked_at: string | null;
}

export interface GrantApi {
  get(path: string): Promise<unknown>;
  post(path: string, body: unknown): Promise<unknown>;
}

export interface PreparedGrant {
  /** Call once the consent is recorded. */
  commit(): Promise<void>;
  /** Call when the consent was not recorded. */
  abandon(): Promise<void>;
}

export async function prepareMcpGrant(clientId: string, api: GrantApi): Promise<PreparedGrant> {
  // Asked for by app, so an old grant is not lost behind the list's limit.
  const { items } = (await api.get(`/mcp-oauth-grants?client_id=${encodeURIComponent(clientId)}`)) as { items: McpGrant[] };
  // Whether a grant exists does not depend on whether any of its Collections still do.
  const existed = items.some((grant) => grant.client_id === clientId && !grant.revoked_at);
  const approve = async () => { await api.post("/mcp-oauth-grants", { client_id: clientId, all_spaces: true }); };
  const nothing = async () => {};
  if (existed) return { commit: approve, abandon: nothing };
  await approve();
  return { commit: nothing, abandon: async () => { await api.post("/mcp-oauth-grants/revoke", { client_id: clientId }); } };
}

export interface ConsentReply {
  ok: boolean;
  json(): Promise<unknown>;
}

/** The grant could not be taken back after a refused consent. */
export class GrantNotRevokedError extends Error {}

/**
 * Sends the consent and settles the grant to match. Returns where to send the person next, or
 * undefined when the consent was recorded but the reply names no address.
 */
export async function consentWithGrant(grant: PreparedGrant | null, send: () => Promise<ConsentReply>): Promise<string | undefined> {
  let reply: ConsentReply;
  try {
    reply = await send();
    if (!reply.ok) throw new Error("Authorization could not be completed. Restart the connection.");
  } catch (error) {
    // Refused, or no answer at all: a new grant is taken back, an earlier one was never changed.
    try { await grant?.abandon(); } catch { throw new GrantNotRevokedError(); }
    throw error;
  }
  // The server has recorded the consent from here on, so nothing is undone.
  await grant?.commit();
  const result = (await reply.json().catch(() => null)) as { url?: string; uri?: string; redirect_uri?: string } | null;
  return result?.url ?? result?.uri ?? result?.redirect_uri;
}
