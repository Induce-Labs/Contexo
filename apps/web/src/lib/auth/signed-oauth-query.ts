/** Keep the issuer-signed OAuth request fields when resuming a browser flow. */
export function signedOAuthQuery(search: string): string {
  const query = new URLSearchParams(search);
  const names = new Set(query.getAll("ba_param"));
  const expiresAt = Number(query.get("exp")) * 1000;
  if (query.getAll("sig").length !== 1 || !names.size || !Number.isFinite(expiresAt) || expiresAt <= Date.now()) {
    throw new Error("The authorization request expired. Restart the connection.");
  }
  const signed = new URLSearchParams();
  for (const [key, value] of query) {
    if (key === "sig" || key === "ba_param" || names.has(key)) signed.append(key, value);
  }
  return signed.toString();
}
