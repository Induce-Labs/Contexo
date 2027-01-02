// Prepares coLift's OAuth client. It connects to nothing: review the SQL, then run it on the sign-in database.
// Usage: node scripts/register-colift-client.mjs <rest-resource> <redirect-uri> <secret-file> <sql-file>
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { existsSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const [resource, redirectUri, secretFile, sqlFile] = process.argv.slice(2);
if (!sqlFile) throw new Error("Usage: register-colift-client.mjs <rest-resource> <redirect-uri> <secret-file> <sql-file>");
new URL(resource);
// http is only for local development: a "native" client on this computer. Anywhere else it must be https.
const redirect = new URL(redirectUri);
const local = redirect.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(redirect.hostname);
if (!local && redirect.protocol !== "https:") throw new Error("The redirect URI must use https, or http on localhost, 127.0.0.1 or [::1].");
const applicationType = local ? "native" : "web";

// Both outputs are checked first, so a refusal never leaves a secret that no SQL registers.
if (resolve(secretFile) === resolve(sqlFile)) throw new Error("The secret file and the SQL file must be different.");
for (const path of [secretFile, sqlFile]) {
  if (existsSync(path)) throw new Error(`${path} already exists. Nothing was written.`);
}

const secret = randomBytes(32).toString("base64url");
const hashed = createHash("sha256").update(secret).digest("base64url");
const text = (value) => `'${String(value).replaceAll("'", "''")}'`;
const json = (value) => `${text(JSON.stringify(value))}::jsonb`;
const schema = '"contexo_auth_prototype"';

const sql = `BEGIN;
INSERT INTO ${schema}."oauthResource" ("id","identifier","name","accessTokenTtl","createdAt","updatedAt")
VALUES (${text(randomUUID())}, ${text(resource)}, 'Contexo REST API', 600, now(), now())
ON CONFLICT ("identifier") DO UPDATE SET "accessTokenTtl" = 600, "updatedAt" = now();
INSERT INTO ${schema}."oauthClient" ("id","clientId","clientSecret","name","redirectUris","tokenEndpointAuthMethod",
  "grantTypes","responseTypes","scopes","requirePKCE","applicationType","createdAt","updatedAt")
VALUES (${text(randomUUID())}, 'colift', ${text(hashed)}, 'coLift', ${json([redirectUri])}, 'client_secret_post',
  ${json(["authorization_code", "refresh_token"])}, ${json(["code"])},
  ${json(["openid", "profile", "email", "offline_access"])}, true, ${text(applicationType)}, now(), now());
INSERT INTO ${schema}."oauthClientResource" ("id","clientId","resourceId","createdAt")
VALUES (${text(randomUUID())}, 'colift', ${text(resource)}, now());
COMMIT;
`;

// The SQL goes first; if the secret cannot be written after it, the SQL is removed again.
writeFileSync(sqlFile, sql, { flag: "wx" });
try {
  writeFileSync(secretFile, `CONTEXO_CLIENT_SECRET=${secret}\n`, { flag: "wx", mode: 0o600 });
} catch (error) {
  rmSync(sqlFile, { force: true });
  throw error;
}
console.log(`Wrote ${sqlFile} and ${secretFile}. Keep the secret file out of git.`);
