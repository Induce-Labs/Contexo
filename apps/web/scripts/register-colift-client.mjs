// Prepares coLift's OAuth client. It connects to nothing: review the SQL, then run it on the sign-in database.
// Usage: node scripts/register-colift-client.mjs <rest-resource> <redirect-uri> <secret-file> <sql-file>
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { writeFileSync } from "node:fs";

const [resource, redirectUri, secretFile, sqlFile] = process.argv.slice(2);
if (!sqlFile) throw new Error("Usage: register-colift-client.mjs <rest-resource> <redirect-uri> <secret-file> <sql-file>");
new URL(resource);
// The sign-in server accepts http only for a "native" client on this computer, which is local development.
const applicationType = new URL(redirectUri).protocol === "http:" ? "native" : "web";

const secret = randomBytes(32).toString("base64url");
const hashed = createHash("sha256").update(secret).digest("base64url");
const text = (value) => `'${String(value).replaceAll("'", "''")}'`;
const json = (value) => `${text(JSON.stringify(value))}::jsonb`;
const schema = '"contexo_auth_prototype"';

writeFileSync(secretFile, `CONTEXO_CLIENT_SECRET=${secret}\n`, { flag: "wx", mode: 0o600 });
writeFileSync(sqlFile, `BEGIN;
INSERT INTO ${schema}."oauthResource" ("id","identifier","name","createdAt","updatedAt")
VALUES (${text(randomUUID())}, ${text(resource)}, 'Contexo REST API', now(), now())
ON CONFLICT ("identifier") DO NOTHING;
INSERT INTO ${schema}."oauthClient" ("id","clientId","clientSecret","name","redirectUris","tokenEndpointAuthMethod",
  "grantTypes","responseTypes","scopes","requirePKCE","applicationType","createdAt","updatedAt")
VALUES (${text(randomUUID())}, 'colift', ${text(hashed)}, 'coLift', ${json([redirectUri])}, 'client_secret_post',
  ${json(["authorization_code", "refresh_token"])}, ${json(["code"])},
  ${json(["openid", "profile", "email", "offline_access"])}, true, ${text(applicationType)}, now(), now());
INSERT INTO ${schema}."oauthClientResource" ("id","clientId","resourceId","createdAt")
VALUES (${text(randomUUID())}, 'colift', ${text(resource)}, now());
COMMIT;
`, { flag: "wx" });
console.log(`Wrote ${sqlFile} and ${secretFile}. Keep the secret file out of git.`);
