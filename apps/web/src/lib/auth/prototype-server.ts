import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { headers } from "next/headers";
import { Kysely, PostgresDialect } from "kysely";
import { Pool } from "pg";

import { prototypeOptions } from "./prototype-options";
import { signInLimitHooks } from "./sign-in-limit";

const liveOrigin = "https://contexo-seven.vercel.app";
const developmentEndpoint = /^ep-holy-bonus-bi23et19(?:-pooler)?\.c-5\.ap-southeast-1\.aws\.neon\.tech$/;
const liveMcpResource = "https://api-development-6311b4bd.up.railway.app/knowledge/mcp";

function makePrototype() {
  if (process.env.CONTEXO_AUTH_PROTOTYPE_ENABLED !== "1") return null;

  const { CONTEXO_AUTH_PROTOTYPE_DATABASE_URL: databaseUrl, CONTEXO_AUTH_PROTOTYPE_SECRET: secret,
    CONTEXO_AUTH_PROTOTYPE_GOOGLE_ID: clientId, CONTEXO_AUTH_PROTOTYPE_GOOGLE_SECRET: clientSecret } = process.env;
  if (!databaseUrl || !secret || secret.length < 32 || !clientId || !clientSecret) {
    throw new Error("Self-hosted auth settings are incomplete.");
  }
  const url = new URL(databaseUrl);
  if (url.protocol !== "postgresql:" || !developmentEndpoint.test(url.hostname) ||
      url.username !== "contexo_auth_prototype_app" ||
      url.pathname !== "/neondb" || url.searchParams.get("sslmode") !== "verify-full" ||
      url.searchParams.has("options")) {
    throw new Error("Self-hosted auth requires its restricted TLS-verified development database login.");
  }
  const pool = new Pool({ connectionString: databaseUrl, max: 2 });
  const db = new Kysely({ dialect: new PostgresDialect({ pool }) });
  const database = { db, type: "postgres", schemaName: "contexo_auth_prototype" } as const;
  const options = prototypeOptions({ baseURL: liveOrigin, resource: liveMcpResource, database, secret, google: { clientId, clientSecret } });
  return betterAuth({ ...options, hooks: signInLimitHooks(), plugins: [...options.plugins, nextCookies()] });
}

let auth: ReturnType<typeof makePrototype> | undefined;

export function getStagingAuthPrototype(request: Request) {
  if (new URL(request.url).origin !== liveOrigin) return null;
  if (auth === undefined) auth = makePrototype();
  return auth;
}

export async function stagingAuthFromHeaders() {
  if (process.env.NEXT_PUBLIC_CONTEXO_AUTH_PROTOTYPE !== "1") return null;
  const requestHeaders = new Headers(await headers());
  if (requestHeaders.get("host") !== new URL(liveOrigin).host) return null;
  const prototype = getStagingAuthPrototype(new Request(liveOrigin, { headers: requestHeaders }));
  if (!prototype) throw new Error("Self-hosted auth is disabled.");
  return { prototype, requestHeaders };
}
