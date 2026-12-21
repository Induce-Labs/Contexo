/** Keep the issuer-signed OAuth request fields when resuming a browser flow. */
export function signedOAuthQuery(search: string): string {
  const query = new URLSearchParams(search);
  const names = new Set(query.getAll("ba_param"));
  if (!query.has("sig") || !names.size) {
    throw new Error("The authorization request expired. Restart the connection.");
  }
  const signed = new URLSearchParams();
  for (const [key, value] of query) {
    if (key === "sig" || key === "ba_param" || names.has(key)) signed.append(key, value);
  }
  return signed.toString();
}
