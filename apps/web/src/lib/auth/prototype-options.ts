import { cimd } from "@better-auth/cimd";
import { fetchClientMetadataResource } from "@better-auth/cimd/node";
import { oauthProvider } from "@better-auth/oauth-provider";
import type { BetterAuthOptions } from "better-auth";
import { jwt } from "better-auth/plugins";
import { APIError } from "better-auth/api";

const stagingPublicOrigin = "https://contexo-staging.vercel.app";
/** Seconds. A first-party app's access token cannot be withdrawn, so it is kept short. */
export const restAccessTokenSeconds = 600;
export const prototypeBasePath = "/api/auth-prototype";
export const stagingMcpResource = "https://api-staging-248f20d0.up.railway.app/knowledge/mcp";

const stagingOAuthClients = new Set([
  "https://chatgpt.com/oauth/client.json",
  "https://claude.ai/oauth/mcp-oauth-client-metadata",
  "https://claude.ai/oauth/mcp-oauth-client-metadata/confidential_client",
]);

export function prototypeOptions({
  baseURL = stagingPublicOrigin,
  resource = stagingMcpResource,
  restResource,
  database,
  secret,
  google,
}: {
  baseURL?: string;
  resource?: string;
  /** The REST API, for first-party apps. Only clients linked to it in the database can ask for it. */
  restResource?: string;
  database: BetterAuthOptions["database"];
  secret: string;
  google: { clientId: string; clientSecret: string };
}) {
  const basePath = prototypeBasePath;
  return {
    baseURL,
    basePath,
    database,
    secret,
    trustedOrigins: [baseURL],
    advanced: {
      cookiePrefix: baseURL === stagingPublicOrigin ? "contexo-staging-auth-prototype" : "contexo-self-hosted-auth",
      database: {
        generateId: ({ model }) => `${model === "user" && baseURL === stagingPublicOrigin ? "stg_ba_" : ""}${crypto.randomUUID()}`,
      },
    },
    databaseHooks: {
      user: {
        create: {
          before: async (user) => {
            if (!user.emailVerified) {
              throw new APIError("FORBIDDEN", { message: "Use a verified Google account." });
            }
          },
        },
      },
    },
    emailAndPassword: { enabled: true, disableSignUp: true, requireEmailVerification: true },
    account: { accountLinking: { enabled: false } },
    socialProviders: {
      google,
    },
    plugins: [
      jwt({
        disableSettingJwtHeader: true,
        jwt: { issuer: new URL(basePath, baseURL).href, audience: baseURL },
      }),
      oauthProvider({
        loginPage: "/auth/mcp-sign-in",
        consentPage: "/auth/mcp-consent",
        // Reconnects and first-time connections use the same authorize endpoint.
        // Require an explicit account choice for every interactive request.
        selectAccount: { page: "/auth/mcp-sign-in", shouldRedirect: () => true },
        scopes: ["openid", "profile", "email", "offline_access"],
        grantTypes: ["authorization_code", "refresh_token"],
        // Only the REST API's tokens are shortened: the MCP resource keeps the default lifetime.
        resources: restResource ? [resource, { identifier: restResource, accessTokenTtl: restAccessTokenSeconds }] : [resource],
        allowDynamicClientRegistration: false,
      }),
      cimd({
        metadataProfile: "mcp-2026-07-28",
        fetchClientMetadataResource,
        isMetadataDocumentUrlAllowed: (url) => stagingOAuthClients.has(url),
      }),
    ],
  } satisfies BetterAuthOptions;
}
